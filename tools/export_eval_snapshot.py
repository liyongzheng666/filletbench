"""Export the public reader's data from the 2026-11-23 first-round evidence.

Usage: python3 tools/export_eval_snapshot.py /path/to/dual-kernel-eval-runal-full-r1
No model, kernel or network access is needed. Run from any working directory.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

KERNELS = ("OCC", "SMLib")
DESTINATION = Path(__file__).resolve().parents[1] / "web/experiments/dual-kernel-eval"
BUNDLE_HASHES = {
    "viewer.js": "abd1e151e1bd888a13c76123e52c4e85f0aa2361168c3dce09d85717ff341b30",
    "three-LICENSE.txt": "4c40a1ef62450b857c3b2aaf294936304cd552d965fbcd9d32d4c5bcf4ba4454",
}
PRIVATE = re.compile(r"(?:/(?:Users|home|private|tmp)/|[A-Za-z]:\\|https?://|file:|"
                     r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b)", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def public_text(value):
    require(isinstance(value, str) and not PRIVATE.search(value), "Unexpected text in public field")
    return value


def keyed(rows):
    result = {}
    for row in rows:
        key = row["case"], row["kernel"], row["variant"]
        require(key not in result, f"Duplicate slot {key}")
        result[key] = row
    return result


def mesh_id(ref, reachable):
    if not ref:
        return None
    identifier = ref["id"]
    require(re.fullmatch(r"[0-9a-f]{24}", identifier)
            and ref["path"] == f"mesh-assets/{identifier}.js", "Invalid mesh reference")
    reachable.add(identifier)
    return identifier


def mesh_bytes(directory, identifier):
    source = directory / f"mesh-assets/{identifier}.js"
    require(source.resolve().is_relative_to(directory), "Mesh must belong to this run")
    text = source.read_text()
    prefix = f'window.FilletBench3D.receiveMesh("{identifier}",'
    require(text.startswith(prefix) and text.endswith(");\n"), "Unknown mesh wrapper")
    payload = text[len(prefix):-3]
    require(digest(payload.encode())[:24] == identifier, "Mesh content hash mismatch")
    geometry = json.loads(payload)
    require({"vertices", "triangles"} <= geometry.keys() <= {"vertices", "triangles", "face_ids", "edges", "fault_edges"},
            "Unknown mesh fields")

    def numbers(value):
        if isinstance(value, list):
            return all(numbers(item) for item in value)
        return type(value) in (int, float) and math.isfinite(value)

    for key, value in geometry.items():
        if key == "fault_edges":
            for edge in value:
                require(set(edge) == {"id", "points"} and str(edge["id"]).isdigit() and numbers(edge["points"]),
                        "Unknown annotated mesh data")
        else:
            require(numbers(value), f"Non-numeric mesh data in {key}")
    return text.encode()


def project_slot(raw, report, check, task, reachable, local_checks):
    for key in ("outcome", "native_call_started", "target_correct"):
        require(raw.get(key) == report.get(key) == check.get(key), f"Slot sources disagree on {key}")
    source_hash = raw["source_sha256"]
    require(re.fullmatch(r"[0-9a-f]{64}", source_hash) and check["calibrated_source_match"]
            and source_hash == task["source_sha256"] == report["source_sha256"], "Input fingerprint mismatch")
    require(raw["action"] == report["action"] and raw["lane"] == task["mode"]
            and raw["full_task_verdict"] == "unverified", "Unexpected action or independent verdict")
    action = raw["action"]
    exchange = report.get("exchange") or {}
    summary_hash = check.get("summary_sha256")
    require(summary_hash is None or re.fullmatch(r"[0-9a-f]{64}", summary_hash), "Bad summary fingerprint")
    result = {
        "lane": raw["lane"], "outcome": raw["outcome"], "native": raw["native_call_started"],
        "action": {"edges": action["edges"], "radii": action["radii_mm"], "trim": action["trim_mode"],
                   "plan": action["plan"]}, "expectedEdges": check.get("expected_edges"),
        "expectedTrim": report.get("expected_trim_mode"), "expectedRadii": report["radii"],
        "target": check.get("target_correct"),
        "input": mesh_id(report.get("input_3d"), reachable),
        "result": mesh_id(report.get("result_3d"), reachable),
        "sameInput": report["input_returned_unchanged"], "partial": bool(report.get("partial_candidate")),
        "review": report["task_review"]["label"], "reviewTone": report["task_review"]["tone"],
        "readback": exchange.get("label"), "readbackIssues": [
            issue.replace("，详见内核摘要", "") for issue in exchange.get("issues", [])
        ],
        "qualityIssues": report.get("native_quality_issues", []), "reason": raw.get("reason"),
        "sourceHash": source_hash, "summaryHash": summary_hash,
    }
    if report.get("native_diagnostic"):
        result["contours"] = report["native_diagnostic"]["contour_states"]
    if report.get("process_diagnostic"):
        result["signal"] = report["process_diagnostic"]["signal"]
    if "api_code" in exchange:
        result["apiCode"] = exchange["api_code"]
    if report.get("case08_measurement"):
        m = report["case08_measurement"]
        result["radiusMeasurement"] = {key: m[key] for key in ("radius_range_mm", "opening_z_mm", "crossing_observed")}
    if raw["lane"] == "faceface":
        engine = "OCCT" if raw["kernel"] == "OCC" else raw["kernel"]
        audit = local_checks[(engine, action["trim_mode"])]
        result["localGates"] = {key: audit[key] for key in ("trim", "G0_G1_radius", "geometry", "readback_ok")}
    return result


def export(run, output):
    require(not output.is_relative_to(run) and not run.is_relative_to(output), "Keep the source and export separate")
    documents, fingerprints = {}, {}
    for name in ("manifest", "results", "verification", "report-data"):
        content = (run / f"{name}.json").read_bytes()
        documents[name] = json.loads(content)
        fingerprints[name] = digest(content)
    manifest, results, verified, report = (documents[name] for name in documents)
    require(manifest["model_requested"] == results["model_requested"] == report["model"] == "cad-agent"
            and manifest["effort"] == "medium" and manifest["cases"] == 34 and manifest["views"] == 135
            and results["completed"] == 68 and report["case_sessions"]["model_responses"] == 68
            and verified["complete"] and verified["slots"] == 270, "Unexpected run inventory")
    planned = keyed(dict(task, case=batch["case"], kernel=batch["kernel"])
                    for batch in manifest["plan"] for task in batch["tasks"])
    recorded = keyed(row for batch in results["cases"] for row in batch["rows"])
    checks = keyed(verified["checks"])
    report_slots = keyed(variant[k] for case in report["cases"] for variant in case["variants"] for k in KERNELS)
    require(len(planned) == 270 and planned.keys() == recorded.keys() == checks.keys() == report_slots.keys(),
            "Missing, unexpected or duplicate slot")
    local_checks = {(row["engine"], row["mode"]): row for row in report["case36_local_audit"]}
    reachable, cases, routes = set(), [], Counter()
    for case in report["cases"]:
        variants = []
        for v in case["variants"]:
            item = {"id": v["id"], "label": v["label"], "view": v["view_direction"],
                    "base": mesh_id(v["base_3d"], reachable), "constraint": v["OCC"]["constraint"] or v["SMLib"]["constraint"]}
            for kernel in KERNELS:
                key = case["number"], kernel, item["id"]
                slot = project_slot(recorded[key], report_slots[key], checks[key], planned[key], reachable, local_checks)
                item[kernel] = slot
                route = "native" if slot["native"] else slot["outcome"]
                routes[route] += 1
            variants.append(item)
        cases.append({"number": case["number"], "title": case["title"].replace("（PDF 复核）", ""), "variants": variants})
    require(routes == {"native": 177, "explicit_candidate": 4, "plan_submitted_ungraded": 87, "input_only": 2},
            "Unexpected route totals")
    paired = [v for case in cases for v in case["variants"]
              if all(v[k]["lane"] == "native" and v[k]["native"] for k in KERNELS)]
    paired_matches = Counter(sum(v[k]["target"] is True for k in KERNELS) for v in paired)
    require(paired_matches == {2: 55, 1: 4, 0: 15}, "Unexpected calibration outcomes in paired edge operations")
    snapshot = {"model": report["model"], "effort": manifest["effort"], "fingerprints": fingerprints, "cases": cases}

    def check_text(value):
        if isinstance(value, dict):
            for item in value.values():
                check_text(item)
        elif isinstance(value, list):
            for item in value:
                check_text(item)
        elif isinstance(value, str):
            public_text(value)
    check_text(snapshot)
    bundles = {name: (run / name).read_bytes() for name in BUNDLE_HASHES}
    for name, blob in bundles.items():
        require(digest(blob) == BUNDLE_HASHES[name], f"Unreviewed version of {name}")
    meshes = {name: mesh_bytes(run, name) for name in sorted(reachable)}
    asset_dir = output / "mesh-assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    for name, blob in bundles.items():
        (output / name).write_bytes(blob)
    for name, blob in meshes.items():
        (asset_dir / f"{name}.js").write_bytes(blob)
    for file in asset_dir.glob("*.js"):
        if re.fullmatch(r"[0-9a-f]{24}", file.stem) and file.stem not in reachable:
            file.unlink()
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    (output / "snapshot.js").write_text(f"window.FilletBenchEvalSnapshot={payload};\n", encoding="utf-8")
    print(f"Exported {len(cases)} cases, {len(checks)} slots, {len(meshes)} reachable meshes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, default=DESTINATION, help="Data and mesh output directory")
    args = parser.parse_args()
    export(args.run.resolve(), args.output.resolve())
