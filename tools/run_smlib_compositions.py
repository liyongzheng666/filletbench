#!/usr/bin/env python3
"""Execute all 30 SMLib 10.0.0 explicit compositions (Cases 16-21, 23, 33-35)."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "adapters/smlib"))

from build import build as build_common, configuration, sha  # noqa: E402
from run import import_component  # noqa: E402


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


BOOLEAN_VARIANTS = [
    (16, "case1", 1, 6.0),
    (16, "case2", 1, 6.0),
    (17, "cap-r8", 1, 8.0),
    (17, "cap-r4", 1, 4.0),
    (18, "plane-r8", 1, 8.0),
    (18, "plane-r4", 1, 4.0),
    (18, "sheet-r8", 3, 8.0),
    (18, "sheet-r4", 3, 4.0),
    (19, "edge-left", 1, 10.0),
    (19, "face-left", 1, 10.0),
    (19, "direction-right", 1, 10.0),
    (20, "patch-no", 1, 1.0),
    (20, "patch-yes", 1, 1.0),
    (21, "both-stop-r4", 1, 4.0),
    (21, "right-stop-left-continue-r4", 1, 4.0),
    (21, "right-stop-left-continue-r2", 1, 2.0),
    (23, "notch-r2", 1, 2.0),
    (23, "notch-r2p5", 1, 2.5),
    (23, "notch-r2-secondary-r0p5", 1, 2.0),
    (23, "notch-r2p5-secondary-r0p25", 1, 2.5),
]

ANALYTIC_VARIANTS = [
    (33, "asymmetric-ranges", "33-before.fixture.json", "33-asymmetric.fixture.json"),
    (33, "asymmetric-clean", "33-before.fixture.json", "33-asymmetric.fixture.json"),
    (34, "absolute-025", "34-before.fixture.json", "34-absolute-025.fixture.json"),
    (34, "absolute-050", "34-before.fixture.json", "34-absolute-050.fixture.json"),
    (34, "absolute-075", "34-before.fixture.json", "34-absolute-075.fixture.json"),
    (34, "relative-050", "34-before.fixture.json", "34-relative-050.fixture.json"),
    (34, "rho-050-compare", "34-before.fixture.json", "34-absolute-050.fixture.json"),
    (35, "proxy-s1p0", "35-before.fixture.json", "35-proxy-s1p0.fixture.json"),
    (35, "proxy-s0p1", "35-before.fixture.json", "35-proxy-s0p1.fixture.json"),
    (35, "proxy-s10p0", "35-before.fixture.json", "35-proxy-s10p0.fixture.json"),
]


def ensure_runner(config: dict) -> Path:
    src = REPO / "adapters/smlib/compositions_runner.cpp"
    out_bin = REPO / ".cache/smlib-compositions-runner"
    if not out_bin.exists() or src.stat().st_mtime > out_bin.stat().st_mtime:
        cmd = (
            config["compiler"]
            + ["-std=c++17", "-O2", "-DNDEBUG", "-DNOMINMAX", "-DSM_API_EXPORTS", "-DSM_GRAPHICS_CALLBACKS=1",
               "-Wno-overloaded-virtual", "-Wno-deprecated-declarations", "-Wno-inconsistent-missing-override"]
            + config["cxxflags"]
            + ["-I" + str(p) for p in config["includes"]]
            + ["-I" + str(REPO / "adapters/smlib")]
            + [str(src), str(config["library"]), "-Wl,-rpath," + str(config["library"].parent)]
            + config["ldflags"]
            + ["-o", str(out_bin)]
        )
        subprocess.run(cmd, check=True)
    return out_bin


def build_case20_targets_file(dest: Path) -> Path:
    side_job = read(REPO / "data/jobs/20.part01.ordinary_control.r1.json")
    full_job = read(REPO / "data/original-smlib/parity-jobs/parity.20.native-full-front-chain-r1.smlib.json")

    def seg_lines(targets: list[dict]) -> list[str]:
        out = [str(len(targets))]
        for t in targets:
            pts = t.get("samples_mm") or t.get("sample_points_world_mm") or t.get("endpoints_world_mm")
            a = pts[0]
            b = pts[-1]
            m = pts[len(pts) // 2]
            out.append(" ".join(repr(float(x)) for x in (*a, *b, *m)))
        return out

    lines = seg_lines(side_job["targets"]) + seg_lines(full_job["targets"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def main() -> int:
    config = configuration()
    binaries, provenance = build_common(config)
    runner_bin = ensure_runner(config)
    runs_root = REPO / "runs/smlib-compositions"
    jobs_dir = REPO / "data/original-smlib/composition-jobs"
    runs_root.mkdir(parents=True, exist_ok=True)
    jobs_dir.mkdir(parents=True, exist_ok=True)

    # Import base SMB components once per (case_num, comp_idx)
    imported_cache: dict[tuple[int, int], tuple[Path, dict]] = {}

    def get_imported(case_num: int, comp_idx: int) -> tuple[Path, dict]:
        key = (case_num, comp_idx)
        if key not in imported_cache:
            fixture_path = REPO / f"data/fixtures/{case_num}.json"
            fixture = read(fixture_path)
            imp_job = {"source_fixture_sha256": sha(fixture_path), "component_index": comp_idx}
            imp_dir, imp, _ = import_component(imp_job, fixture, binaries, provenance, 120)
            smb = imp_dir / "component-1.smb"
            if not smb.is_file():
                raise RuntimeError(f"Failed to import {fixture_path} comp {comp_idx}: {imp}")
            imported_cache[key] = (smb, imp)
        return imported_cache[key]

    case20_targets_file = build_case20_targets_file(runs_root / "_imports/case20_targets.txt")
    index_rows = []

    # Part 2A: Boolean + native SmApiFilletEdges compositions (20 variants)
    for num, vid, comp_idx, radius_mm in BOOLEAN_VARIANTS:
        case_file = REPO / f"data/original-occ/cases/{num:02d}.json"
        case_meta = read(case_file)
        fixture_rel = f"data/fixtures/{num}.json"
        fixture_path = REPO / fixture_rel
        job_id = f"comp.{num:02d}.{vid}.smlib"
        req_rel = f"data/original-smlib/composition-jobs/{job_id}.json"
        req_path = REPO / req_rel
        run_dir = runs_root / job_id

        job_spec = {
            "schema_version": 1,
            "job_id": job_id,
            "role": "original_explicit_composition",
            "number": num,
            "variant_id": vid,
            "component_index": comp_idx,
            "radius_mm": radius_mm,
            "source_brep": case_meta["source_brep"],
            "source_sha256": case_meta["source_sha256"],
            "source_fixture_json": fixture_rel,
            "source_fixture_sha256": sha(fixture_path),
            "original_case_file_sha256": sha(case_file),
            "method": "explicit_smlib_composition",
        }
        write(req_path, job_spec)

        smb_path, imp_meta = get_imported(num, comp_idx)
        cmd = [str(runner_bin), "boolean_case", str(num), vid, str(smb_path), str(run_dir)]
        if num == 20:
            cmd.append(str(case20_targets_file))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"[FAIL] {job_id}: rc={proc.returncode} stderr={proc.stderr.strip()}")
        rep = read(run_dir / "run_report.json") if (run_dir / "run_report.json").is_file() else {"api_success": False, "raw_status": -1}
        rb_ok = bool(rep.get("readback_valid"))
        api_ok = bool(rep.get("api_success"))

        summary = {
            "schema_version": 1,
            "job_id": job_id,
            "job_file": req_rel,
            "engine": "SMLib",
            "engine_version": config["engine_version"],
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "source_brep": case_meta["source_brep"],
            "source_sha256": case_meta["source_sha256"],
            "source_fixture_json": fixture_rel,
            "source_fixture_sha256": job_spec["source_fixture_sha256"],
            "component_index": comp_idx,
            "radius_mm": radius_mm,
            "method": "explicit_smlib_composition",
            "input_import": {"passed": True, "component_index": comp_idx},
            "selection_passed": True,
            "execution": {
                "native_call_started": True,
                "native_api_success": api_ok,
                "native_api_raw_status": rep.get("raw_status"),
                "elapsed_seconds": rep.get("elapsed_seconds"),
                "recipe_note": rep.get("recipe_note"),
                "extra": rep.get("extra", {}),
            },
            "gates": {
                "native_valid": {"passed": bool(rep.get("result_valid"))},
                "native_readback": {"passed": rb_ok, "readback_status": rep.get("readback_status")},
            },
            "source_feature_passed": False,
        }
        write(run_dir / "summary.json", summary)
        outcome = "passed_readback" if (api_ok and rb_ok) else ("api_ok_readback_failed" if api_ok else "api_failed")
        print(f"  {job_id:42s} api={rep.get('raw_status')} valid={rep.get('result_valid')} rb={rb_ok} -> {outcome}")
        index_rows.append({
            "number": num,
            "variant_id": vid,
            "job_id": job_id,
            "kind": "boolean_composition",
            "request_path": req_rel,
            "run_dir": f"runs/smlib-compositions/{job_id}",
            "summary": f"runs/smlib-compositions/{job_id}/summary.json",
            "outcome": outcome,
        })

    # Part 2B: Native SMLib analytic NURBS compositions (10 variants: Cases 33, 34, 35)
    for num, vid, _before_fix, _result_fix in ANALYTIC_VARIANTS:
        case_file = REPO / f"data/original-occ/cases/{num:02d}.json"
        case_meta = read(case_file)
        fixture_rel = f"data/fixtures/{num}.json"
        fixture_path = REPO / fixture_rel
        job_id = f"comp.{num:02d}.{vid}.smlib"
        req_rel = f"data/original-smlib/composition-jobs/{job_id}.json"
        req_path = REPO / req_rel
        run_dir = runs_root / job_id

        job_spec = {
            "schema_version": 1,
            "job_id": job_id,
            "role": "original_explicit_composition",
            "number": num,
            "variant_id": vid,
            "component_index": 1,
            "radius_mm": None,
            "source_brep": case_meta["source_brep"],
            "source_sha256": case_meta["source_sha256"],
            "source_fixture_json": fixture_rel,
            "source_fixture_sha256": sha(fixture_path),
            "original_case_file_sha256": sha(case_file),
            "method": "explicit_smlib_composition",
        }
        write(req_path, job_spec)

        cmd = [str(runner_bin), "analytic_case", str(num), vid, str(run_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"[FAIL] {job_id}: rc={proc.returncode} stderr={proc.stderr.strip()}")
        rep = read(run_dir / "run_report.json") if (run_dir / "run_report.json").is_file() else {"api_success": False, "raw_status": -1}
        rb_ok = bool(rep.get("readback_valid"))
        api_ok = bool(rep.get("api_success"))

        summary = {
            "schema_version": 1,
            "job_id": job_id,
            "job_file": req_rel,
            "engine": "SMLib",
            "engine_version": config["engine_version"],
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "source_brep": case_meta["source_brep"],
            "source_sha256": case_meta["source_sha256"],
            "source_fixture_json": fixture_rel,
            "source_fixture_sha256": job_spec["source_fixture_sha256"],
            "component_index": 1,
            "radius_mm": None,
            "method": "explicit_smlib_composition",
            "input_import": {"passed": True, "component_index": 1},
            "selection_passed": True,
            "execution": {
                "native_call_started": True,
                "native_api_success": api_ok,
                "native_api_raw_status": rep.get("raw_status"),
                "elapsed_seconds": rep.get("elapsed_seconds"),
                "recipe_note": rep.get("recipe_note"),
                "extra": rep.get("extra", {}),
            },
            "gates": {
                "native_valid": {"passed": bool(rep.get("result_valid"))},
                "native_readback": {"passed": rb_ok, "readback_status": rep.get("readback_status")},
            },
            "source_feature_passed": False,
        }
        write(run_dir / "summary.json", summary)
        outcome = "passed_readback" if (api_ok and rb_ok) else ("api_ok_readback_failed" if api_ok else "api_failed")
        print(f"  {job_id:42s} api={rep.get('raw_status')} valid={rep.get('result_valid')} rb={rb_ok} -> {outcome}")
        index_rows.append({
            "number": num,
            "variant_id": vid,
            "job_id": job_id,
            "kind": "analytic_nurbs_composition",
            "request_path": req_rel,
            "run_dir": f"runs/smlib-compositions/{job_id}",
            "summary": f"runs/smlib-compositions/{job_id}/summary.json",
            "outcome": outcome,
        })

    write(runs_root / "index.json", {"schema_version": 1, "count": len(index_rows), "rows": index_rows})
    print(f"Completed {len(index_rows)} SMLib explicit compositions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
