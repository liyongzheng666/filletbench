"""Derive compact task diagrams from the public calibrated CAD meshes."""
import json
from math import sqrt
from pathlib import Path

from export_eval_snapshot import DESTINATION, require


def read(path):
    return json.loads(path.read_text())


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def unit(v):
    length = sqrt(dot(v,v))
    return [x/length for x in v]


def project(mesh, targets, camera, basis=None):
    if isinstance(basis, dict) and all(k in basis for k in ("screen_right", "screen_up", "toward_viewer")):
        forward = unit(basis["toward_viewer"])
        right = unit(basis["screen_right"])
        up = unit(basis["screen_up"])
    else:
        forward = unit(camera)
        right = unit([-forward[1], forward[0], 0]) if abs(forward[2]) < .999 else [1,0,0]
        up = [forward[1]*right[2]-forward[2]*right[1], forward[2]*right[0]-forward[0]*right[2],
              forward[0]*right[1]-forward[1]*right[0]]
    vertices = mesh["vertices"]
    xy = [(dot(v,right), -dot(v,up)) for v in vertices]
    bound = [min(p[i] for p in xy) for i in range(2)] + [max(p[i] for p in xy) for i in range(2)]
    scale = min(364/max(bound[2]-bound[0],1e-8), 224/max(bound[3]-bound[1],1e-8))
    def coords(p):
        return [round(p[0]*scale + 200 - (bound[0]+bound[2])*scale/2),
                round(p[1]*scale + 130 - (bound[1]+bound[3])*scale/2)]
    grid = [coords(p) for p in xy]
    polygons = []
    # Flat parts can be filled economically. Dense curved meshes use the CAD edge
    # polylines to keep the task figure collection small.
    if len(mesh["triangles"]) <= 400:
        faces = mesh.get("face_ids") or [0]*len(mesh["triangles"])
        order = sorted(enumerate(mesh["triangles"]),key=lambda p:sum(dot(vertices[i],forward) for i in p[1]))
        for i,tri in order:
            polygons.append([faces[i]%4,*[x for k in tri for x in grid[k]]])
    def polyline(points):
        projected = [coords((dot(v,right),-dot(v,up))) for v in points]
        return [x for i,p in enumerate(projected) if i == 0 or p != projected[i-1] for x in p]
    def lines(edges):
        return [line for points in edges if len(line:=polyline(points)) >= 4]
    edge_points = [e.get("points",[]) if isinstance(e,dict) else e for e in mesh.get("edges",[])]
    marks = [t.get("samples_mm",[]) for t in targets if t.get("target_kind") not in ("result_witness","source_wall_boundary")]
    if not marks and edge_points:
        # Face-face cases (e.g. Case 36) have selected finite walls rather than shared edge targets.
        marks = edge_points
    return {"faces":polygons,"edges":lines(edge_points),"targets":lines(marks)}


def main():
    web = DESTINATION.parents[1]
    raw = (DESTINATION/"snapshot.js").read_text()
    snapshot = json.loads(raw.removeprefix("window.FilletBenchEvalSnapshot=").removesuffix(";\n"))
    figures, references, cameras = {},{},{}
    for case in snapshot["cases"]:
        num = case["number"]
        original = read(web/f"data/original-occ/cases/{num:02d}.json")
        reference = original.get("reference") or {}
        references[num] = {"id":original["id"],"page":reference.get("page"),
                           "crop":reference.get("suggested_crop"),"hash":reference.get("expected_pdf_sha256")}
        cam = original.get("camera")
        if isinstance(cam, dict) and all(k in cam for k in ("screen_right", "screen_up", "toward_viewer")):
            cameras[str(num)] = {"screen_right": cam["screen_right"], "screen_up": cam["screen_up"], "toward_viewer": cam["toward_viewer"]}
        by_id = {v["id"]:v for v in original["variants"]}
        for v in case["variants"]:
            source = by_id[v["id"]]
            path = source.get("operation_mesh") or source.get("base_mesh") or original["base_mesh"]
            require((web/path).resolve().is_relative_to(web),"Mesh must be public")
            mesh = read(web/path)
            require(mesh["vertices"], f"Empty task input for {num}/{v['id']}")
            targets = source.get("operation_targets") or source.get("base_targets") or source.get("targets") or []
            figures[f"{num}/{v['id']}"] = project(mesh,targets,v["view"],basis=cam if isinstance(cam,dict) else None)
    payload = json.dumps({"figures":figures,"references":references,"cameras":cameras},ensure_ascii=False,separators=(",",":"),allow_nan=False)
    (DESTINATION/"task-figures.js").write_text(f"window.FilletBenchTaskFigures={payload};\n")
    print(f"{len(figures)} diagrams from public CAD meshes")


if __name__=="__main__":
    main()
