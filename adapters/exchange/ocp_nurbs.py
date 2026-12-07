"""Export finite OCCT BREP curves, NURBS supports, and original topology via OCP without repair."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex, BRepBuilderAPI_NurbsConvert
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.Geom import Geom_BSplineCurve, Geom_BSplineSurface, Geom_TrimmedCurve
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.GeomConvert import GeomConvert
from OCP.gp import gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import (
    TopAbs_COMPOUND,
    TopAbs_COMPSOLID,
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_REVERSED,
    TopAbs_SHELL,
    TopAbs_SOLID,
    TopAbs_VERTEX,
    TopAbs_WIRE,
)
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS, TopoDS_Iterator
from OCP.TopTools import TopTools_IndexedMapOfShape

REPO = Path(__file__).resolve().parents[2]
TOLERANCE = 1e-7


def xyz(pt: gp_Pnt) -> list[float]:
    return [float(pt.X()), float(pt.Y()), float(pt.Z())]


def indexed_shapes(shape, shape_type):
    imap = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, shape_type, imap)
    return [imap.FindKey(i) for i in range(1, imap.Extent() + 1)]


def face_area(shape) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return float(props.Mass())


def solid_volume(shape) -> float:
    total = 0.0
    for solid in indexed_shapes(shape, TopAbs_SOLID):
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, props)
        total += float(props.Mass())
    return total


def edge_length(edge) -> float:
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    return float(props.Mass())


def shape_type_name(shape) -> str:
    t = shape.ShapeType()
    if t == TopAbs_SOLID:
        return "Solid"
    if t == TopAbs_SHELL:
        return "Shell"
    if t == TopAbs_FACE:
        return "Face"
    if t == TopAbs_COMPOUND:
        return "Compound"
    if t == TopAbs_COMPSOLID:
        return "CompSolid"
    return str(t)


def metrics(shape) -> dict:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return dict(
        valid=bool(BRepCheck_Analyzer(shape).IsValid()),
        shape_type=shape_type_name(shape),
        faces=len(indexed_shapes(shape, TopAbs_FACE)),
        edges=len(indexed_shapes(shape, TopAbs_EDGE)),
        vertices=len(indexed_shapes(shape, TopAbs_VERTEX)),
        solids=len(indexed_shapes(shape, TopAbs_SOLID)),
        shells=len(indexed_shapes(shape, TopAbs_SHELL)),
        area=face_area(shape),
        volume=solid_volume(shape),
        bbox=[float(xmin), float(ymin), float(zmin), float(xmax), float(ymax), float(zmax)],
    )


def iter_components(shape):
    t = shape.ShapeType()
    if t in (TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE):
        yield shape
    elif t in (TopAbs_COMPOUND, TopAbs_COMPSOLID):
        it = TopoDS_Iterator(shape)
        while it.More():
            yield from iter_components(it.Value())
            it.Next()
    else:
        raise ValueError(f"Unsupported source component: {shape_type_name(shape)}")


def full_knots_curve(bs: Geom_BSplineCurve) -> list[float]:
    out = []
    for i in range(1, bs.NbKnots() + 1):
        k = float(bs.Knot(i))
        out.extend([k] * int(bs.Multiplicity(i)))
    return out


def full_knots_surface_u(bs: Geom_BSplineSurface) -> list[float]:
    out = []
    for i in range(1, bs.NbUKnots() + 1):
        k = float(bs.UKnot(i))
        out.extend([k] * int(bs.UMultiplicity(i)))
    return out


def full_knots_surface_v(bs: Geom_BSplineSurface) -> list[float]:
    out = []
    for i in range(1, bs.NbVKnots() + 1):
        k = float(bs.VKnot(i))
        out.extend([k] * int(bs.VMultiplicity(i)))
    return out


def point_to_edge_dist(edge, pt: gp_Pnt) -> float:
    v = BRepBuilderAPI_MakeVertex(pt).Vertex()
    ext = BRepExtrema_DistShapeShape(edge, v)
    ext.Perform()
    if not ext.IsDone():
        raise ValueError("BRepExtrema_DistShapeShape failed")
    return float(ext.Value())


def finite_curve(edge) -> dict:
    adaptor = BRepAdaptor_Curve(edge)
    orig_first = float(adaptor.FirstParameter())
    orig_last = float(adaptor.LastParameter())
    curve_handle = BRep_Tool.Curve_s(edge, orig_first, orig_last)
    if curve_handle is None:
        raise ValueError("Edge has no 3D curve")
    trimmed = Geom_TrimmedCurve(curve_handle, orig_first, orig_last)
    bs = GeomConvert.CurveToBSplineCurve_s(trimmed)
    if bs.IsPeriodic():
        bs.SetNotPeriodic()
    first = float(bs.FirstParameter())
    last = float(bs.LastParameter())
    bs.Segment(first, last)

    points = [bs.Value(first + (last - first) * i / 32.0) for i in range(33)]
    orig_pts = [adaptor.Value(orig_first + (orig_last - orig_first) * i / 32.0) for i in range(33)]
    converted_edge = BRepBuilderAPI_MakeEdge(bs, first, last).Edge()

    errors = [point_to_edge_dist(edge, p) for p in points]
    errors += [point_to_edge_dist(converted_edge, p) for p in orig_pts]
    max_err = max(errors)
    if max_err > TOLERANCE:
        raise ValueError(f"Finite source curve conversion changed geometry: {max_err}")

    knots = full_knots_curve(bs)
    poles = [xyz(bs.Pole(i)) for i in range(1, bs.NbPoles() + 1)]
    weights = [float(bs.Weight(i)) if bs.IsRational() else 1.0 for i in range(1, bs.NbPoles() + 1)]
    deg = int(bs.Degree())
    if len(knots) != len(poles) + deg + 1:
        raise ValueError("Unclamped finite curve")
    return dict(
        degree=deg,
        knots=knots,
        poles=poles,
        weights=weights,
        source_evaluation_error_mm=max_err,
        source_evaluation_error_method="bidirectional sampled distance to original finite curve",
        original_range=[float(orig_first), float(orig_last)],
        exported_range=[first, last],
        exported_endpoints=[xyz(points[0]), xyz(points[-1])],
        exported_polyline=[xyz(p) for p in points],
    )


def finite_surface(support_face, original_face):
    raw_surf = BRep_Tool.Surface_s(support_face)
    bs = GeomConvert.SurfaceToBSplineSurface_s(raw_surf.Copy())
    if bs.IsUPeriodic():
        bs.SetUNotPeriodic()
    if bs.IsVPeriodic():
        bs.SetVNotPeriodic()
    u0, u1, v0, v1 = BRepTools.UVBounds_s(support_face)
    bs.Segment(float(u0), float(u1), float(v0), float(v1))
    domain = [float(u0), float(u1), float(v0), float(v1)]

    orig_surf = BRep_Tool.Surface_s(original_face)
    ou0, ou1, ov0, ov1 = BRepTools.UVBounds_s(original_face)

    samples = []
    reverse = []
    for a in (0.07, 0.3, 0.5, 0.7, 0.93):
        for b in (0.07, 0.3, 0.5, 0.7, 0.93):
            u = domain[0] + (domain[1] - domain[0]) * a
            v = domain[2] + (domain[3] - domain[2]) * b
            pt = bs.Value(u, v)
            proj_orig = GeomAPI_ProjectPointOnSurf(pt, orig_surf)
            if proj_orig.NbPoints() < 1:
                raise ValueError("Failed projecting converted point onto original surface")
            err = float(proj_orig.LowerDistance())

            ou = float(ou0) + (float(ou1) - float(ou0)) * a
            ov = float(ov0) + (float(ov1) - float(ov0)) * b
            opt = orig_surf.Value(ou, ov)
            proj_new = GeomAPI_ProjectPointOnSurf(opt, bs, domain[0], domain[1], domain[2], domain[3])
            if proj_new.NbPoints() < 1:
                raise ValueError("Failed projecting original point onto converted surface")
            rev_err = float(proj_new.LowerDistance())
            nu_p, nv_p = proj_new.LowerDistanceParameters()
            if max(err, rev_err) > TOLERANCE:
                raise ValueError(f"Support conversion changed source surface: {max(err, rev_err)}")
            samples.append(dict(uv=[u, v], point=xyz(pt), source_evaluation_error_mm=err))
            reverse.append(dict(original_uv=[ou, ov], exported_uv=[float(nu_p), float(nv_p)], source_evaluation_error_mm=rev_err))

    nu, nv = int(bs.NbUPoles()), int(bs.NbVPoles())
    poles = [[xyz(bs.Pole(i, j)) for j in range(1, nv + 1)] for i in range(1, nu + 1)]
    is_rat = bs.IsURational() or bs.IsVRational()
    weights = [[float(bs.Weight(i, j)) if is_rat else 1.0 for j in range(1, nv + 1)] for i in range(1, nu + 1)]
    data = dict(
        degree_u=int(bs.UDegree()),
        degree_v=int(bs.VDegree()),
        knots_u=full_knots_surface_u(bs),
        knots_v=full_knots_surface_v(bs),
        poles=poles,
        weights=weights,
        domain=domain,
        source_samples=samples,
        original_support_reverse_samples=reverse,
    )
    return data, bs, domain


def export_component(source, identifier: str) -> dict:
    conv = BRepBuilderAPI_NurbsConvert(source, False)
    converted = conv.Shape()
    src_faces = [TopoDS.Face_s(f) for f in indexed_shapes(source, TopAbs_FACE)]
    conv_faces = [TopoDS.Face_s(f) for f in indexed_shapes(converted, TopAbs_FACE)]
    src_edges = [TopoDS.Edge_s(e) for e in indexed_shapes(source, TopAbs_EDGE)]
    conv_edges = [TopoDS.Edge_s(e) for e in indexed_shapes(converted, TopAbs_EDGE)]
    src_verts = [TopoDS.Vertex_s(v) for v in indexed_shapes(source, TopAbs_VERTEX)]
    conv_verts = [TopoDS.Vertex_s(v) for v in indexed_shapes(converted, TopAbs_VERTEX)]
    if (len(src_faces), len(src_edges), len(src_verts)) != (len(conv_faces), len(conv_edges), len(conv_verts)):
        raise ValueError("Support conversion changed topology")

    vert_pts = [BRep_Tool.Pnt_s(v) for v in src_verts]

    def edge_id(edge) -> int:
        for i, existing in enumerate(src_edges, 1):
            if existing.IsSame(edge):
                return i
        raise ValueError("Edge not found in source edge map")

    def vertex_id(pt_xyz: list[float]) -> int:
        p = gp_Pnt(*pt_xyz)
        dists = [p.Distance(vp) for vp in vert_pts]
        nearest = min(range(len(dists)), key=lambda idx: dists[idx])
        if dists[nearest] > TOLERANCE:
            raise ValueError(f"Finite curve endpoint differs from original vertex: {dists[nearest]}")
        return nearest + 1

    edge_data = []
    for i, edge in enumerate(src_edges, 1):
        c = finite_curve(edge)
        edge_data.append(
            dict(
                id=i,
                vertices=[vertex_id(p) for p in c["exported_endpoints"]],
                range=c["exported_range"],
                curve=c,
                tolerance=float(BRep_Tool.Tolerance_s(edge)),
                source_polyline=c["exported_polyline"],
                source_length=edge_length(edge),
                source_orientation="Reversed" if edge.Orientation() == TopAbs_REVERSED else "Forward",
            )
        )

    shells = []
    face_number = 0
    src_shells = [TopoDS.Shell_s(sh) for sh in indexed_shapes(source, TopAbs_SHELL)] if source.ShapeType() == TopAbs_SOLID else [source]
    for shell_number, shell in enumerate(src_shells):
        face_data = []
        shell_faces = [TopoDS.Face_s(f) for f in indexed_shapes(shell, TopAbs_FACE)]
        for original in shell_faces:
            face_number += 1
            support_face = TopoDS.Face_s(conv.ModifiedShape(original))
            if abs(face_area(original) - face_area(support_face)) > max(1e-6, face_area(original) * 1e-8):
                raise ValueError("Converted face correspondence failed")
            surface_dict, support_bs, domain = finite_surface(support_face, original)
            outer_wire = BRepTools.OuterWire_s(original)
            loops = []
            for raw_wire in indexed_shapes(original, TopAbs_WIRE):
                wire = TopoDS.Wire_s(raw_wire)
                uses = []
                uv_points = []
                gaps = []
                last_pt = None
                first_pt = None
                wexp = BRepTools_WireExplorer(wire, original)
                while wexp.More():
                    e = wexp.Current()
                    ori_enum = wexp.Orientation()
                    eid = edge_id(e)
                    orient = -1 if ori_enum == TopAbs_REVERSED else 1
                    ad = BRepAdaptor_Curve(e)
                    f0, f1 = float(ad.FirstParameter()), float(ad.LastParameter())
                    first, last = (f0, f1) if orient == 1 else (f1, f0)
                    start_pt = ad.Value(first)
                    if last_pt is not None:
                        gaps.append(float(start_pt.Distance(last_pt)))
                    elif first_pt is None:
                        first_pt = start_pt
                    for j in range(33):
                        pt = ad.Value(first + (last - first) * j / 32.0)
                        proj = GeomAPI_ProjectPointOnSurf(pt, support_bs, domain[0], domain[1], domain[2], domain[3])
                        if proj.NbPoints() < 1 or float(proj.LowerDistance()) > TOLERANCE:
                            raise ValueError("Loop edge does not lie on exported support")
                        u_p, v_p = proj.LowerDistanceParameters()
                        uv_points.append([float(u_p), float(v_p)])
                    last_pt = ad.Value(last)
                    uses.append(dict(id=eid, orientation=orient))
                    wexp.Next()
                if first_pt is not None and last_pt is not None:
                    gaps.append(float(last_pt.Distance(first_pt)))
                if not gaps or max(gaps) > TOLERANCE:
                    raise ValueError(f"Source coedge traversal disconnected: {max(gaps) if gaps else 'empty'}")
                area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(uv_points, uv_points[1:] + uv_points[:1])) / 2.0
                if not math.isfinite(area) or abs(area) < 1e-12:
                    raise ValueError("UV loop orientation is indeterminate")
                is_outer = bool(wire.IsSame(outer_wire))
                loops.append(
                    dict(
                        outer=is_outer,
                        edges=uses,
                        orientation=1 if (area > 0 if is_outer else area < 0) else -1,
                        source_orientation="Reversed" if wire.Orientation() == TopAbs_REVERSED else "Forward",
                        actual_UV_signed_area=area,
                        source_traversal_max_gap_mm=max(gaps),
                    )
                )
            loops.sort(key=lambda lp: not lp["outer"])
            if not loops or not loops[0]["outer"]:
                raise ValueError("Missing outer loop")
            face_data.append(
                dict(
                    id=face_number,
                    orientation=-1 if original.Orientation() == TopAbs_REVERSED else 1,
                    surface=surface_dict,
                    loops=loops,
                    source_area=face_area(original),
                    source_orientation="Reversed" if original.Orientation() == TopAbs_REVERSED else "Forward",
                )
            )
        shells.append(dict(is_void=shell_number > 0, closed=bool(shell.Closed()), faces=face_data))

    face_uses = defaultdict(list)
    for sh in shells:
        for f in sh["faces"]:
            for lp in f["loops"]:
                for u in lp["edges"]:
                    face_uses[u["id"]].append(dict(face_id=f["id"], orientation=u["orientation"]))
    nonmanifold = [dict(edge_id=eid, uses=uses) for eid, uses in face_uses.items() if len(uses) > 2]
    topology_audit = dict(
        method="all preserved source face-loop coedge incidences",
        edge_use_count_distribution=dict(Counter(len(uses) for uses in face_uses.values())),
        nonmanifold_edges=nonmanifold,
    )
    return dict(
        id=identifier,
        kind=shape_type_name(source).lower(),
        tolerance=TOLERANCE,
        vertices=[dict(id=i, point=xyz(BRep_Tool.Pnt_s(v)), tolerance=float(BRep_Tool.Tolerance_s(v))) for i, v in enumerate(src_verts, 1)],
        edges=edge_data,
        shells=shells,
        source_stats=metrics(source),
        source_topology_audit=topology_audit,
        conversion_method="OCP GeomConvert.CurveToBSplineCurve + BRepBuilderAPI_NurbsConvert; original topology preserved",
        loop_orientation_method="actual signed UV area of ordered BRepTools_WireExplorer coedge traversal",
    )


def export(case_number: int, source_brep: Path, operation_brep: Path, output_path: Path) -> dict:
    src = source_brep.resolve()
    op = operation_brep.resolve()
    out = output_path.resolve()
    for p in (src, op, out):
        if not p.is_relative_to(REPO):
            raise ValueError(f"Path must stay within repository: {p}")
    shape = TopoDS.Shape_s(BRep_Builder().Shape()) if False else None
    from OCP.TopoDS import TopoDS_Shape
    shape = TopoDS_Shape()
    if not BRepTools.Read_s(shape, str(op), BRep_Builder()):
        raise ValueError(f"Failed reading operation BREP: {op}")
    stats = metrics(shape)
    if not stats["valid"]:
        raise ValueError("Invalid operation BREP; no repair allowed")
    record = dict(
        schema_version=1,
        case_number=case_number,
        exchange_kind="exact_NURBS_and_topology_ocp_bridge_no_USD",
        source_brep=src.relative_to(REPO).as_posix(),
        source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
        operation_input_brep=op.relative_to(REPO).as_posix(),
        operation_input_sha256=hashlib.sha256(op.read_bytes()).hexdigest(),
        source_stats=stats,
        source_faces_preserved=True,
        healing=False,
        stitching=False,
        exporter_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        components=[export_component(c, f"case{case_number:02d}-op-component-{i}") for i, c in enumerate(iter_components(shape), 1)],
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(status="exported", case=case_number, output=out.relative_to(REPO).as_posix(), components=len(record["components"]))))
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, required=True)
    parser.add_argument("--source-brep", type=Path, required=True)
    parser.add_argument("--operation-brep", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    export(args.case, args.source_brep, args.operation_brep, args.output)


if __name__ == "__main__":
    main()
