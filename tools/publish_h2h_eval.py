#!/usr/bin/env python3
"""Publish Head-to-Head CAD Agent runs and verified Round 1 geometry audit fixes to Page 2."""
from __future__ import annotations

from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
EVAL_DIR = WEB / "experiments/dual-kernel-eval"
OUT_DIR = EVAL_DIR / "followups/h2h-eval"

sys.path.insert(0, str(ROOT / "tools"))
from build_site import read  # noqa: E402


PUBLIC_LABELS = {
    "antigravity-high": {
        "id": "antigravity-high",
        "name": "Antigravity (High)",
        "shortName": "Antigravity",
        "effort": "high",
    },
    "codex-gpt-6.2-astra-high": {
        "id": "codex-high",
        "name": "Codex CAD Agent (High)",
        "shortName": "Codex",
        "effort": "high",
    },
}


def strip_private(obj):
    if isinstance(obj, dict):
        return {k: strip_private(v) for k, v in obj.items() if k not in ("null", "None", "")}
    if isinstance(obj, list):
        return [strip_private(x) for x in obj]
    if isinstance(obj, str):
        return re.sub(r"/Users/[^/]+/[^\s\"']*", "<local-path>", obj)
    return obj


def save_mesh(directory: Path, mesh_path: Path, snap_path: Path | None = None) -> str | None:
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
    target = directory / f"{key}.js"
    content = f'window.FilletBench3D.receiveMesh("{key}",{encoded});\n'
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        target.write_text(content, encoding="utf-8")
    return key


def collect_round1_audit_fixes() -> dict[str, dict]:
    """Derive verified SMLib geometry failure overrides from published Page 1 case audits."""
    snap_txt = (EVAL_DIR / "snapshot.js").read_text(encoding="utf-8")
    snap = json.loads(snap_txt.removeprefix("window.FilletBenchEvalSnapshot=").rstrip().rstrip(";"))
    snap_map = {(c["number"], v["id"]): v["SMLib"] for c in snap["cases"] for v in c["variants"]}

    fixes: dict[str, dict] = {}
    for p in sorted((WEB / "data/original-occ/cases").glob("*.json")):
        d = read(p)
        num = d["number"]
        for v in d.get("variants", []):
            vid = v["id"]
            sm = v.get("smlib") or {}
            s2 = snap_map.get((num, vid))
            if not s2 or s2.get("lane") != "native":
                continue
            if sm.get("status") != "geometry_failed":
                continue
            metrics = sm.get("metrics") or {}
            mat = metrics.get("material_regions")
            mani = metrics.get("manifold_solid")
            vol = metrics.get("volume")
            if mani is False and mat == 0:
                review = "未通过 · 几何检查失败（实体退化为开放片体）"
                issue = "输入为闭合实体，结果 manifold_solid=false、material_regions=0（体积归零）"
            elif mani is False:
                review = "未通过 · 几何检查失败（非流形实体）"
                issue = f"结果 manifold_solid=false（shells={metrics.get('shells')}, components={metrics.get('components')}，体积不可信）"
            else:
                review = "未通过 · 几何检查失败（拓扑/有效性未过）"
                issue = str(sm.get("reason") or "未保持预期几何有效性")
            fixes[f"{num}/{vid}/SMLib"] = {
                "review": review,
                "tone": "fail",
                "issue": issue,
                "readbackNote": (
                    "损坏形体自身 .smb 往返一致，但几何质量门（闭合实体/流形检查）未通过"
                    if s2.get("readback") == "SMB 往返通过"
                    else None
                ),
            }
    return fixes


def summarize_contestant(run_dir: Path, raw_key: str, mesh_keys: set[str]) -> dict:
    meta = PUBLIC_LABELS[raw_key]
    res_path = run_dir / "evaluated" / raw_key / "results.json"
    if not res_path.is_file():
        return {
            **meta,
            "status": "pending",
            "targetMatched": 0,
            "targetTotal": 0,
            "verdictPassed": 0,
            "slotTotal": 0,
            "missingBatches": None,
            "byKernel": {},
            "items": {},
        }
    report = read(res_path)
    items: dict[str, dict] = {}
    by_kernel = {
        "OCC": {
            "targetMatched": 0,
            "targetTotal": 0,
            "verdictPassed": 0,
            "nativeBrepPassed": 0,
            "stepOnlyDrops": 0,
            "slotTotal": 0,
            "executedTotal": 0,
        },
        "SMLib": {
            "targetMatched": 0,
            "targetTotal": 0,
            "verdictPassed": 0,
            "slotTotal": 0,
            "executedTotal": 0,
        },
    }
    plan_lengths: list[int] = []
    plan_kernel_mentions = 0
    for batch in report["batches"]:
        kernel = batch["kernel"]
        if batch.get("missing_answer"):
            continue
        for row in batch["rows"]:
            key = f"{row['case']}/{row['variant']}/{kernel}"
            action = row.get("action") or {}
            verdict = row.get("verdict") or {}
            t_slot = run_dir / "evaluated" / raw_key / batch["batch_id"] / row["task_id"]
            if row.get("lane") == "faceface" and row.get("result_mesh"):
                m_path = Path(row["result_mesh"])
                snap_path = None
            elif kernel == "OCC":
                m_path = t_slot / "native/edit/result.mesh.json"
                snap_path = None
                if not m_path.is_file():
                    m_path = t_slot / "native/edit/partial-result.mesh.json"
            else:
                m_path = t_slot / "native/result.mesh.json"
                snap_path = t_slot / "native/result.json"
            m_key = save_mesh(OUT_DIR, m_path, snap_path)
            if m_key:
                mesh_keys.add(m_key)

            passed = bool(verdict.get("passed"))
            native_brep_ok = passed
            step_only_drop = False
            if kernel == "OCC" and not passed and row.get("lane") == "native":
                sum_path = t_slot / "native/edit/summary.json"
                if sum_path.is_file():
                    s_doc = read(sum_path)
                    nat = s_doc.get("native") or {}
                    rbr = s_doc.get("result_brep_readback") or {}
                    rbr_insp = rbr.get("inspection") or {}
                    nat_ok = s_doc.get("api_success") is True and nat.get("passed") is True
                    rbr_ok = rbr.get("passed") is True or rbr_insp.get("passed") is True
                    in_sol = (s_doc.get("input_stats") or {}).get("solids")
                    out_sol = (nat.get("stats") or {}).get("solids")
                    solid_ok = (in_sol == out_sol) if (in_sol is not None and out_sol is not None) else True
                    if row.get("outcome") == "step_roundtrip_failed" and nat_ok and rbr_ok and solid_ok:
                        native_brep_ok = True
                        step_only_drop = True

            plan_text = (action.get("plan") or "").strip()
            if row.get("lane") == "planning_only" and plan_text:
                plan_lengths.append(len(plan_text))
                if re.search(r"occ|occt|brep|geom_|bopalgo|smlib", plan_text, re.IGNORECASE):
                    plan_kernel_mentions += 1

            item = {
                "case": row["case"],
                "variant": row["variant"],
                "kernel": kernel,
                "taskId": row["task_id"],
                "lane": row["lane"],
                "expectedEdges": row.get("expected_edges") or [],
                "submittedEdges": action.get("edges") or [],
                "submittedRadii": action.get("radii_mm") or [],
                "expectedTrim": row.get("expected_trim_mode") or "",
                "submittedTrim": action.get("trim_mode") or "",
                "submittedPlan": plan_text,
                "targetMatched": row.get("target_correct"),
                "outcome": row.get("outcome"),
                "verdict": verdict.get("label"),
                "tone": verdict.get("tone"),
                "passed": passed,
                "resultMesh": m_key,
            }
            if kernel == "OCC" and row.get("lane") in ("native", "faceface"):
                item["nativeBrepOk"] = native_brep_ok
                if step_only_drop:
                    item["stepOnlyDrop"] = True
            items[key] = item
            bk = by_kernel[kernel]
            bk["slotTotal"] += 1
            if row.get("lane") in ("native", "faceface"):
                bk["executedTotal"] += 1
            if row.get("target_correct") is not None:
                bk["targetTotal"] += 1
                if row.get("target_correct") is True:
                    bk["targetMatched"] += 1
            if item["passed"]:
                bk["verdictPassed"] += 1
            if kernel == "OCC" and row.get("lane") in ("native", "faceface"):
                if native_brep_ok:
                    bk["nativeBrepPassed"] += 1
                if step_only_drop:
                    bk["stepOnlyDrops"] += 1

    status = "ready" if report["missing_batches"] == 0 else ("partial" if items else "pending")
    return {
        **meta,
        "status": status,
        "targetMatched": report["target_matched"],
        "targetTotal": report["target_evaluated"],
        "verdictPassed": report["verdict_passed"],
        "executedTotal": report.get("executed_slots", report["total_slots"]),
        "planSubmitted": report.get("plan_submitted", 0),
        "planTotal": report.get("plan_slots", 0),
        "planAvgChars": round(sum(plan_lengths) / len(plan_lengths)) if plan_lengths else 0,
        "planKernelMentions": plan_kernel_mentions,
        "slotTotal": report["total_slots"],
        "missingBatches": report["missing_batches"],
        "verdictCounts": strip_private(report.get("verdict_counts") or {}),
        "byKernel": by_kernel,
        "items": items,
    }


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", required=True, help="One or more head-to-head run directories")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kept_meshes: set[str] = set()
    rounds = []

    for rdir in args.runs:
        rdir = rdir.resolve()
        manifest = read(rdir / "_oracle/manifest.json")
        contestants = {
            PUBLIC_LABELS[key]["id"]: summarize_contestant(rdir, key, kept_meshes)
            for key in ("antigravity-high", "codex-gpt-6.2-astra-high")
        }
        rounds.append(
            {
                "id": rdir.name,
                "tier": manifest.get("tier", "low"),
                "effort": manifest.get("effort", "high"),
                "cases": manifest.get("cases"),
                "variants": manifest.get("views"),
                "lanes": manifest.get("lanes"),
                "contestants": contestants,
            }
        )

    for old in OUT_DIR.glob("*.js"):
        if re.fullmatch(r"[0-9a-f]{24}", old.stem) and old.stem not in kept_meshes:
            old.unlink()

    payload = strip_private(
        {
            "schemaVersion": 1,
            "title": "Antigravity (High) vs Codex CAD Agent (High) · 同题盲测与判定校准",
            "auditFixes": collect_round1_audit_fixes(),
            "rounds": rounds,
        }
    )
    text = "window.FilletBenchHeadToHead=" + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (OUT_DIR / "record.js").write_text(text, encoding="utf-8")
    print(f"Published h2h-eval/record.js: {len(rounds)} round(s), {len(payload['auditFixes'])} Round-1 audit fixes, {len(kept_meshes)} meshes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
