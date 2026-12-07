"""Export sanitized plan-review verdicts and Case 05 R5 STEP readback diagnostics into web/experiments/dual-kernel-eval."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = ROOT / "web/experiments/dual-kernel-eval"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_mesh_js(dest_dir: Path, mesh_data: dict) -> str:
    payload = {
        "vertices": mesh_data["vertices"],
        "triangles": mesh_data["triangles"],
        "face_ids": mesh_data.get("face_ids") or [],
        "edges": mesh_data.get("edges") or [],
    }
    if mesh_data.get("fault_edges"):
        payload["fault_edges"] = [
            {"points": e["points"], "label": str(e.get("marker") or f"E{e.get('edge_index', '')}")}
            for e in mesh_data["fault_edges"]
            if e.get("points")
        ]
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    (dest_dir / f"{key}.js").write_text(f'window.FilletBench3D.receiveMesh("{key}",{raw});\n', encoding="utf-8")
    return key


def export_plan_reviews(eval_run: Path) -> int:
    review_path = eval_run / "plan-review/review.json"
    data = read_json(review_path)
    items = {}
    for row in data.get("rows", []):
        key = f"{int(row['case'])}/{row['variant']}/{row['kernel']}"
        items[key] = {
            "verdict": row.get("verdict"),
            "verdict_label": row.get("verdict_label"),
            "analysis": row.get("analysis"),
            "block": row.get("block"),
            "action": row.get("action"),
            "oracle": row.get("oracle"),
            "plan_sha256": row.get("plan_sha256"),
            "geometry_score_admitted": bool(row.get("geometry_score_admitted", False)),
            "execution_state": row.get("execution_state", "not_executed"),
        }
    out = {
        "scope": data.get("scope"),
        "results_sha256": data.get("results_sha256"),
        "reviewed": len(items),
        "verdicts": data.get("plan_verdicts", {}),
        "by_kernel": data.get("by_kernel", {}),
        "items": items,
    }
    raw = json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    (EXPERIMENT / "plan-reviews.js").write_text(f"window.FilletBenchPlanReviews={raw};\n", encoding="utf-8")
    return len(items)


def export_case05_readback(eval_run: Path) -> str:
    src = eval_run / "step-readback-05-r5"
    dest = EXPERIMENT / "followups/case05-r5"
    dest.mkdir(parents=True, exist_ok=True)
    before_key = write_mesh_js(dest, read_json(src / "before-export.mesh.json"))
    after_key = write_mesh_js(dest, read_json(src / "after-step-read.mesh.json"))
    diag = read_json(src / "diagnostics.json")
    meas = read_json(src / "edge-measurements.json")

    rows = []
    for r in meas.get("rows", []):
        b = r.get("brep_before") or {}
        d = r.get("readback_default") or {}
        rows.append({
            "marker": r.get("marker"),
            "step_entity": r.get("step_entity"),
            "brep_gap_mm": b.get("gap_mm"),
            "brep_tol_mm": b.get("edge_tolerance_mm"),
            "readback_gap_mm": d.get("gap_mm"),
            "readback_tol_mm": d.get("edge_tolerance_mm"),
            "readback_excess_mm": d.get("excess_mm"),
        })

    record = {
        "case": 5,
        "variant": "part01-r5",
        "kernel": "OCC",
        "beforeMesh": before_key,
        "afterMesh": after_key,
        "frame": diag.get("frame"),
        "view": diag.get("view_direction") or [0.5064379, -0.7232683, 0.4694716],
        "areaDeltaMm2": diag.get("area_delta_mm2"),
        "areaLimitMm2": diag.get("area_limit_mm2"),
        "defaultCurveFaults": meas.get("default_curve_faults"),
        "rebuildPcurveCurveFaults": meas.get("rebuild_pcurve_curve_faults"),
        "stepFileUncertaintyMm": meas.get("step_file_uncertainty_mm"),
        "rows": rows,
    }
    raw = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)
    (dest / "record.js").write_text(f"window.FilletBenchCase05Readback={raw};\n", encoding="utf-8")
    return f"{before_key} / {after_key}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-run", type=Path, required=True, help="Path to local CAD Agent eval-run directory")
    args = parser.parse_args()
    n_reviews = export_plan_reviews(args.eval_run)
    meshes = export_case05_readback(args.eval_run)
    print(f"Exported {n_reviews} plan reviews and Case 05 R5 STEP readback meshes ({meshes}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
