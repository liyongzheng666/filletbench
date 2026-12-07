#!/usr/bin/env python3
"""Publish all 25 SMLib native parity runs to Page 1 (original-occ) and Page 2 (dual-kernel-eval followups)."""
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


def main() -> int:
    index_path = ROOT / "runs/smlib-native-parity/index.json"
    index = read(index_path)
    by_case: dict[int, list[dict]] = {}
    for row in index["rows"]:
        by_case.setdefault(int(row["number"]), []).append(row)

    EVAL_PARITY_DIR.mkdir(parents=True, exist_ok=True)
    eval_items = {}
    summary_counts = {"passed_readback": 0, "api_ok_readback_failed": 0, "api_failed": 0, "import_failed": 0}

    for num, rows in sorted(by_case.items()):
        case_path = WEB / f"data/original-occ/cases/{num:02d}.json"
        case = read(case_path)
        for row in rows:
            vid = row["variant_id"]
            job_id = row["job_id"]
            run_dir = ROOT / row["run_dir"]
            job_file = ROOT / row["request_path"]
            job = read(job_file)
            summary_path = ROOT / row["summary"]
            summary = read(summary_path)
            ex = summary.get("execution", {})
            res_json = read(run_dir / "result.json") if (run_dir / "result.json").is_file() else {}
            stats = strip_private(res_json.get("native_stats", {}))
            rb_ok = bool((summary.get("gates") or {}).get("native_readback", {}).get("passed"))
            import_ok = bool((summary.get("input_import") or {}).get("passed"))
            api_ok = bool(ex.get("native_api_success"))
            raw_status = ex.get("native_api_raw_status")

            dest = WEB / f"data/original-smlib/runs/{job_id}"
            write(dest / "summary.json", strip_private(sanitize(summary)))
            write(dest / "request.json", strip_private(sanitize(job)))
            pub_summary = (dest / "summary.json").relative_to(WEB).as_posix()
            pub_summary_sha = digest(dest / "summary.json")

            view = next(v for v in case["variants"] if v["id"] == vid)

            if not import_ok:
                summary_counts["import_failed"] += 1
                reason = "已实测 SMLib 10.0.0 精确 NURBS 导入门：整周无母线缝圆柱面在无自动缝合/修复条件下未通过原生拓扑有效性检查（AssertValid），未进入圆角调用。"
                view["smlib"] = {
                    "status": "not_run",
                    "label": "实测导入门未过 · 无缝柱面",
                    "reason": reason,
                    "mesh": None,
                    "before_mesh": None,
                    "summary": pub_summary,
                    "version": summary.get("engine_version", "10.0.0"),
                    "method": "SmApiFilletEdges",
                    "source_job_id": job_id,
                    "source_sha256": job["source_sha256"],
                    "radius_mm": job["radius_mm"],
                    "pairing_status": "no_comparable_run",
                    "evidence_kind": "fresh_run",
                    "source_feature_passed": False,
                    "outcome": "import_failed",
                    "request_file": row["request_path"],
                    "published_summary_sha256": pub_summary_sha,
                    "original_case_file_sha256": job["original_case_file_sha256"],
                }
                eval_items[f"{num}/{vid}"] = {
                    "case": num,
                    "variant": vid,
                    "jobId": job_id,
                    "outcome": "import_failed",
                    "tone": "fail",
                    "statusLabel": "同约束补跑 · 无缝柱面导入门未过",
                    "reason": reason,
                    "executionPath": "精确 NURBS 导入门（无自动缝合/修复）",
                    "apiCode": None,
                    "readback": "不适用（未通过导入门）",
                    "beforeMesh": None,
                    "resultMesh": None,
                    "stats": {},
                    "summarySha256": pub_summary_sha,
                }
                continue

            p1_before = publish_page1_mesh(run_dir / "before.mesh.json", run_dir / "before.json")
            p1_after = publish_page1_mesh(run_dir / "result.mesh.json", run_dir / "result.json")
            unchanged = bool(p1_after and p1_after == p1_before)

            if not api_ok:
                summary_counts["api_failed"] += 1
                p1_status = "api_failed"
                p1_label = "同约束补跑 · API 返回 1001"
                p1_reason = f"SMLib 10.0.0 原生调用返回 {raw_status}；保留失败候选供对照，未生成目标圆角。"
                a_tone = "fail"
                a_label = f"同约束补跑 · SMLib 调用失败（返回 {raw_status}）"
                a_rb = "SMB 往返通过（保留未改变候选）" if rb_ok else "SMB 往返未通过"
            elif not rb_ok:
                summary_counts["api_ok_readback_failed"] += 1
                p1_status = "geometry_failed"
                p1_label = "同约束补跑 · SMB 读回异常"
                p1_reason = f"SMLib 10.0.0 原生调用返回 {raw_status} 并生成候选，但独立 SMB 读回校验未通过；保留候选几何供核对。"
                a_tone = "fail"
                a_label = "同约束补跑 · 原生返回 1000，SMB 读回校验未过"
                a_rb = "SMB 已读入，几何/属性校验未通过"
            else:
                summary_counts["passed_readback"] += 1
                p1_status = "candidate_unverified"
                p1_label = "同约束补跑 · 候选待核对"
                p1_reason = "按与 OCC 同源/同操作输入及相同目标边与半径补跑 SMLib 10.0.0，原生调用返回 1000 且 SMB 读回通过；仍待人工外观终审。"
                a_tone = "pending"
                a_label = "同约束补跑 · SMLib 原生构建与 SMB 读回通过（首轮仅方案）"
                a_rb = "SMB 往返通过"

            view["smlib"] = {
                "status": p1_status,
                "label": p1_label,
                "reason": p1_reason,
                "mesh": p1_after,
                "before_mesh": p1_before,
                "summary": pub_summary,
                "version": summary.get("engine_version", "10.0.0"),
                "method": ex.get("native_api", "SmApiFilletEdges"),
                "source_job_id": job_id,
                "source_sha256": job["source_sha256"],
                "radius_mm": job["radius_mm"],
                "pairing_status": row["pairing_status"],
                "pairing_note": "同源部件与相同有限目标边/半径约束的 SMLib 10.0.0 实跑。",
                "evidence_kind": "fresh_run",
                "source_feature_passed": False,
                "unchanged_input": unchanged,
                "raw_status": raw_status,
                "outcome": summary.get("outcome"),
                "metrics": stats,
                "parameters": {
                    "radius_mm": job["radius_mm"],
                    "xsect_type": job["xsect_type"],
                    "continuity": job["continuity"],
                },
                "request_file": row["request_path"],
                "reproduce": f"python tools/run_smlib_native_parity.py",
                "raw_summary_sha256": digest(summary_path),
                "published_summary_sha256": pub_summary_sha,
                "original_case_file_sha256": job["original_case_file_sha256"],
            }

            a_before = save_eval_mesh(EVAL_PARITY_DIR, run_dir / "before.mesh.json", run_dir / "before.json")
            a_after = save_eval_mesh(EVAL_PARITY_DIR, run_dir / "result.mesh.json", run_dir / "result.json")
            eval_items[f"{num}/{vid}"] = {
                "case": num,
                "variant": vid,
                "jobId": job_id,
                "mode": row["mode"],
                "outcome": summary.get("outcome"),
                "tone": a_tone,
                "statusLabel": a_label,
                "reason": p1_reason,
                "executionPath": "SMLib 10.0.0 双步顺序边圆角补跑" if row["mode"] == "sequential" else "SMLib 10.0.0 同约束原生边圆角补跑",
                "apiCode": raw_status,
                "readback": a_rb,
                "unchangedInput": unchanged,
                "beforeMesh": a_before,
                "resultMesh": a_after,
                "stats": {
                    k: stats[k]
                    for k in ("faces", "edges", "vertices", "area", "volume", "valid", "manifold_solid")
                    if k in stats
                },
                "summarySha256": pub_summary_sha,
            }

        write(case_path, case)

    record = {
        "schema": "filletbench.dual-kernel-smlib-parity.v1",
        "inFirstRound": False,
        "engine": "SMLib",
        "engineVersion": index.get("engine_version", "10.0.0"),
        "count": len(eval_items),
        "summaryCounts": summary_counts,
        "items": eval_items,
    }
    encoded = json.dumps(record, ensure_ascii=False, indent=2)
    (EVAL_PARITY_DIR / "record.js").write_text(f"window.FilletBenchSmlibParity={encoded};\n", encoding="utf-8")
    print(json.dumps({"published": len(eval_items), "summaryCounts": summary_counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
