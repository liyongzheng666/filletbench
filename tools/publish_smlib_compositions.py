#!/usr/bin/env python3
"""Publish all 30 SMLib 10.0.0 explicit composition runs to Page 1 and merge all 55 runs into Page 2."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
EVAL_PARITY_DIR = WEB / "experiments/dual-kernel-eval/followups/smlib-parity"
sys.path.insert(0, str(ROOT / "tools"))

from build_site import digest, mesh as publish_page1_mesh, read, sanitize, write  # noqa: E402


def strip_private(obj):
    if isinstance(obj, dict):
        return {k: strip_private(v) for k, v in obj.items() if k not in ("null", "None", "")}
    if isinstance(obj, list):
        return [strip_private(x) for x in obj]
    if isinstance(obj, str):
        return re.sub(r"/Users/[A-Za-z][^\s/\"']+/", "<local>/", obj)
    return obj


def save_eval_mesh(directory: Path, mesh_path: Path, snap_path: Path | None = None) -> str | None:
    if not mesh_path.is_file():
        return None
    raw = read(mesh_path)
    if not raw.get("vertices") or not raw.get("triangles"):
        return None
    out = {"vertices": raw["vertices"], "triangles": raw["triangles"]}
    faces = raw.get("face_ids", raw.get("triangle_face_ids"))
    if faces is not None and len(faces) == len(out["triangles"]):
        out["face_ids"] = faces
    edges = raw.get("edges")
    if not edges and snap_path and snap_path.is_file():
        edges = read(snap_path).get("geometry", {}).get("edges", [])
    if edges:
        out["edges"] = [e["points"] if isinstance(e, dict) else e for e in edges]
    encoded = json.dumps(out, separators=(",", ":"), allow_nan=False)
    key = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{key}.js").write_text(f'window.FilletBench3D.receiveMesh("{key}",{encoded});\n', encoding="utf-8")
    return key


def load_existing_eval_native_items() -> dict:
    rec_path = EVAL_PARITY_DIR / "record.js"
    if not rec_path.is_file():
        return {}
    text = rec_path.read_text(encoding="utf-8")
    m = re.search(r"window\.FilletBenchSmlibParity\s*=\s*(\{.*\});?\s*$", text, re.S)
    if not m:
        return {}
    data = json.loads(m.group(1))
    # Keep the 25 native parity items (exclude any previous composition items so re-runs are idempotent)
    return {k: v for k, v in data.get("items", {}).items() if not str(v.get("jobId", "")).startswith("comp.")}


def main() -> int:
    index = read(ROOT / "runs/smlib-compositions/index.json")
    by_case: dict[int, list[dict]] = {}
    for row in index["rows"]:
        by_case.setdefault(int(row["number"]), []).append(row)

    eval_items = load_existing_eval_native_items()
    comp_counts = {"passed_readback": 0, "api_ok_readback_failed": 0, "api_failed": 0}

    for num, rows in sorted(by_case.items()):
        case_path = WEB / f"data/original-occ/cases/{num:02d}.json"
        case = read(case_path)
        for row in rows:
            vid = row["variant_id"]
            job_id = row["job_id"]
            run_dir = ROOT / row["run_dir"]
            job = read(ROOT / row["request_path"])
            summary = read(ROOT / row["summary"])
            ex = summary.get("execution", {})
            res_json = read(run_dir / "result.json") if (run_dir / "result.json").is_file() else {}
            stats = strip_private(res_json.get("native_stats", {}))
            rb_ok = bool((summary.get("gates") or {}).get("native_readback", {}).get("passed"))
            api_ok = bool(ex.get("native_api_success"))
            raw_status = ex.get("native_api_raw_status")
            recipe_note = ex.get("recipe_note") or "SMLib 10.0.0 同协议显式组合构造"

            dest = WEB / f"data/original-smlib/runs/{job_id}"
            write(dest / "summary.json", strip_private(sanitize(summary)))
            write(dest / "request.json", strip_private(sanitize(job)))
            pub_summary = (dest / "summary.json").relative_to(WEB).as_posix()
            pub_summary_sha = digest(dest / "summary.json")

            p1_before = publish_page1_mesh(run_dir / "before.mesh.json", run_dir / "before.json")
            p1_after = publish_page1_mesh(run_dir / "result.mesh.json", run_dir / "result.json")
            unchanged = bool(p1_after and p1_after == p1_before)

            if not api_ok:
                comp_counts["api_failed"] += 1
                p1_status = "api_failed"
                p1_label = f"显式组合补跑 · API 返回 {raw_status}"
                p1_reason = f"按与 OCC 相同显式组合协议调用 SMLib 10.0.0，原生调用返回 {raw_status}；保留失败候选供对照，未生成目标圆角。"
                a_tone = "fail"
                a_label = f"显式组合补跑 · SMLib 调用失败（返回 {raw_status}）"
                a_rb = "未通过（API 返回失败）"
            elif not rb_ok:
                comp_counts["api_ok_readback_failed"] += 1
                p1_status = "geometry_failed"
                p1_label = "显式组合补跑 · 候选读回未过"
                p1_reason = f"SMLib 10.0.0 显式组合构造返回 {raw_status} 并输出三维网格，但原生 .smb 读回 AssertValid 未通过；保留候选供诊断。"
                a_tone = "fail"
                a_label = "显式组合补跑 · 有候选但读回未过"
                a_rb = "读回未通过（AssertValid 失败）"
            else:
                comp_counts["passed_readback"] += 1
                p1_status = "candidate_unverified"
                p1_label = "显式组合补跑 · 候选待核对"
                p1_reason = "按与 OCC 同协议的显式组合/数学参数在 SMLib 10.0.0 中独立构建，原生验证与 .smb 读回均通过；不计原生自动功能通过，仍待人工外观终审。"
                a_tone = "ok"
                a_label = "显式组合补跑 · 构建与读回通过"
                a_rb = "通过（原生 .smb 读回 AssertValid 通过）"

            view = next(v for v in case["variants"] if v["id"] == vid)
            view["smlib"] = {
                "status": p1_status,
                "label": p1_label,
                "reason": p1_reason,
                "mesh": p1_after,
                "before_mesh": p1_before,
                "summary": pub_summary,
                "version": summary.get("engine_version", "10.0.0"),
                "method": "explicit_smlib_composition",
                "source_job_id": job_id,
                "source_sha256": job["source_sha256"],
                "radius_mm": job["radius_mm"],
                "pairing_status": "matched_explicit_composition",
                "pairing_note": recipe_note,
                "evidence_kind": "fresh_run",
                "source_feature_passed": False,
                "unchanged_input": unchanged,
                "raw_status": raw_status,
                "outcome": row["outcome"],
                "metrics": stats,
                "parameters": {"kind": row["kind"], "radius_mm": job["radius_mm"]},
                "request_file": row["request_path"],
                "reproduce": "python tools/run_smlib_compositions.py",
                "raw_summary_sha256": digest(ROOT / row["summary"]),
                "published_summary_sha256": pub_summary_sha,
                "original_case_file_sha256": job["original_case_file_sha256"],
            }

            a_before = save_eval_mesh(EVAL_PARITY_DIR, run_dir / "before.mesh.json", run_dir / "before.json")
            a_after = save_eval_mesh(EVAL_PARITY_DIR, run_dir / "result.mesh.json", run_dir / "result.json")
            eval_items[f"{num}/{vid}"] = {
                "case": num,
                "variant": vid,
                "jobId": job_id,
                "outcome": row["outcome"],
                "tone": a_tone,
                "statusLabel": a_label,
                "reason": p1_reason,
                "executionPath": "SMLib 10.0.0 显式组合构造（" + ("实体布尔+原生倒圆" if row["kind"] == "boolean_composition" else "原生 NURBS 曲面/缝合构造") + "）",
                "apiCode": raw_status,
                "readback": a_rb,
                "beforeMesh": a_before,
                "resultMesh": a_after,
                "stats": {
                    "faces": stats.get("faces"),
                    "edges": stats.get("edges"),
                    "vertices": stats.get("vertices"),
                    "area": stats.get("area"),
                    "volume": stats.get("volume"),
                    "valid": stats.get("valid"),
                },
                "summarySha256": pub_summary_sha,
            }

        write(case_path, case)
        print(f"Updated Page 1 case {num:02d} ({len(rows)} composition variants)")

    total_counts = {"passed_readback": 0, "api_ok_readback_failed": 0, "api_failed": 0, "import_failed": 0}
    for item in eval_items.values():
        oc = item.get("outcome")
        if oc in total_counts:
            total_counts[oc] += 1

    record = {
        "schemaVersion": 2,
        "engine": "SMLib 10.0.0",
        "title": "SMLib 10.0.0 同约束原生 + 显式组合补跑（55 工况）",
        "count": len(eval_items),
        "nativeParityCount": sum(1 for v in eval_items.values() if not str(v.get("jobId", "")).startswith("comp.")),
        "compositionCount": sum(1 for v in eval_items.values() if str(v.get("jobId", "")).startswith("comp.")),
        "counts": total_counts,
        "compositionCounts": comp_counts,
        "items": eval_items,
    }
    rec_js = "window.FilletBenchSmlibParity=" + json.dumps(strip_private(record), ensure_ascii=False, separators=(",", ":")) + ";\n"
    (EVAL_PARITY_DIR / "record.js").write_text(rec_js, encoding="utf-8")
    print("Published dual-kernel-eval record.js:", record["count"], "total =", record["nativeParityCount"], "native +", record["compositionCount"], "composition")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
