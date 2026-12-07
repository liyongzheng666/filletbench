"""Package the 2026-11-25 Case 17 R8 follow-up for the static experiment page.

Pass the follow-up directory and the exact-source SMLib whole-edge control directory.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from export_eval_snapshot import DESTINATION, require


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_mesh(directory, mesh_path, snapshot=None, cap_points=None):
    raw = read(mesh_path)
    mesh = {k: raw[k] for k in ("vertices", "triangles")}
    faces = raw.get("face_ids", raw.get("triangle_face_ids"))
    if faces is not None:
        require(len(faces) == len(mesh["triangles"]), "Invalid face map")
        mesh["face_ids"] = faces
    edges = raw.get("edges") or (read(snapshot)["geometry"]["edges"] if snapshot else [])
    if edges:
        mesh["edges"] = [e["points"] if isinstance(e, dict) else e for e in edges]
    if cap_points:
        mesh["fault_edges"] = [{"id": "1", "points": cap_points}]
    # Copy only finite numeric geometry, never machine-local metadata.
    def numeric(items):
        return all(numeric(item) if isinstance(item,list) else type(item) in (int,float) for item in items)
    require(all(numeric(value) for key,value in mesh.items() if key != "fault_edges"), "Non-numeric mesh")
    require(not cap_points or numeric(cap_points), "Non-numeric cap")
    encoded = json.dumps(mesh, separators=(",", ":"), allow_nan=False)
    key = hashlib.sha256(encoded.encode()).hexdigest()[:24]
    (directory/f"{key}.js").write_text(f'window.FilletBench3D.receiveMesh("{key}",{encoded});\n')
    return key


def export(run, control, directory):
    first = read(run/"results.json")
    occ_dir, sdk_dir = run/"occ-model", control/"native"
    occ, sdk = read(occ_dir/"summary.json"), read(sdk_dir/"summary.json")
    audit = read(control/"cap-stop-audit.json")
    require((first["case"],first["variant"],first["ranking_admitted"]) == (17,"cap-r8",False),
            "Wrong follow-up identity")
    require(first["source_sha256"] == occ["source_sha256"] == sdk["source_sha256"], "Source mismatch")
    snapshot = (DESTINATION/"snapshot.js").read_text().removeprefix("window.FilletBenchEvalSnapshot=").removesuffix(";\n")
    require(first["original_run_sha256"] == json.loads(snapshot)["fingerprints"]["results"], "Wrong first round")
    require(occ["outcome"]=="local_geometry_verified" and occ["explicit_composition"] and
            all(occ["action_checks"].values()) and occ["brep_review"]["passed"] and occ["step_roundtrip"]["passed"],
            "Unexpected OCC evidence")
    require(sdk["input_import"]["equivalence"]["passed"] and sdk["execution"]["native_api_raw_status"]==1000
            and sdk["execution"]["native_cap_or_limit_option_supplied"] is False and sdk["gates"]["native_readback"]["passed"],
            "Unexpected SMLib control")
    for name, expected in occ["files"].items():
        require(sha(occ_dir/name) == expected, "OCC artifact changed")
    for name, expected in audit["artifact_sha256"].items():
        require(sha(control/name)==expected, "SMLib audit artifact changed")
    cap, = occ["brep_review"]["caps"]
    span = audit["native_face_mapped_mesh_axis_spans"][0]
    with (control/"occupancy.csv").open(newline="") as stream:
        protected = [p for p in csv.DictReader(stream) if float(p["x_mm"]) > cap["x_mm"]]
    changed = sum(p["before"] == "outside" and p["readback_result"] == "inside" for p in protected)
    require(cap["x_mm"]==29 and cap["radius_mm"]==8 and abs(span[1]-70)<1e-6
            and audit["outside_before"]==99 and changed==audit["inside_after_right_of_x29"]==45,
            "Cap measurement mismatch")
    directory.mkdir(parents=True,exist_ok=True)
    trial = {
        "case":17, "variant":"cap-r8", "date":"2026-11-25", "inFirstRound":False,
        "radius":cap["radius_mm"],"stopX":cap["x_mm"],"extentX":70,
        "occMesh":save_mesh(directory,occ_dir/"result.mesh.json",cap_points=cap["curve_points_mm"]),
        "smlibMesh":save_mesh(directory,sdk_dir/"readback.mesh.json",sdk_dir/"readback.json"),
        "capArcLength":cap["arc_length_mm"],"rightInside":audit["inside_after_right_of_x29"],
        "rightProbeCount":len(protected),"smlibX":span,
        "sourceSha256":first["source_sha256"],"firstRoundSha256":first["original_run_sha256"],
        "summarySha256":{"OCC":sha(occ_dir/"summary.json"),"SMLib":sha(sdk_dir/"summary.json"),"probes":sha(control/"cap-stop-audit.json")}
    }
    (directory/"record.js").write_text("window.FilletBenchCap17Followup="+json.dumps(trial,ensure_ascii=False,indent=2)+";\n")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("control",type=Path)
    args=p.parse_args()
    export(args.run,args.control,DESTINATION/"followups/case17-r8")
