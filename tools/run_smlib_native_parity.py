#!/usr/bin/env python3
"""Run all 25 native-edge SMLib parity jobs against local SMLib 10.0.0."""
from __future__ import annotations

import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "adapters/smlib"))

from build import configuration, sha, build as build_common  # noqa: E402
from run import child, import_component, relative  # noqa: E402


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def polyline_length(pts: list[list[float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def target_from_samples(t: dict, idx: int) -> dict:
    pts = t.get("samples_mm") or t.get("polyline") or []
    if len(pts) < 2:
        raise ValueError(f"target {idx} missing samples_mm")
    entry = dict(
        id=t.get("id") or f"target-{idx + 1}",
        samples_mm=pts,
        expected_count=1,
        selector_tolerance_mm=1e-4,
        coverage_tolerance_mm=1e-3,
    )
    if len(pts) == 2:
        entry["endpoints_world_mm"] = [pts[0], pts[1]]
        entry["expected_length_mm"] = polyline_length(pts)
    return entry


def build_sequential_runner(config: dict) -> tuple[Path, dict]:
    src = REPO / "adapters/smlib/sequential_runner.cpp"
    inputs = [src, REPO / "adapters/smlib/json_value.h", REPO / "adapters/smlib/build.py"]
    compiler_version = subprocess.run(config["compiler"] + ["--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    prov = dict(
        engine="SMLib",
        engine_version=config["engine_version"],
        sdk_source_commit=config["sdk_source_commit"],
        core_library_sha256=config["core_library_sha256"],
        compiler=compiler_version,
        consumer_source_sha256={p.name: sha(p) for p in inputs},
    )
    sig = hashlib.sha256(json.dumps(prov, sort_keys=True).encode()).hexdigest()[:20]
    dest = REPO / ".cache/smlib-seq" / sig
    dest.mkdir(parents=True, exist_ok=True)
    binary = dest / "sequential_runner"
    with (dest / "compile.lock").open("w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not binary.exists():
            cmd = (
                config["compiler"]
                + ["-std=c++17", "-O2", "-DNDEBUG", "-DNOMINMAX", "-DSM_API_EXPORTS", "-DSM_GRAPHICS_CALLBACKS=1",
                   "-Wno-overloaded-virtual", "-Wno-deprecated-declarations"]
                + config["cxxflags"]
                + ["-I" + str(p) for p in config["includes"]]
                + [str(src), str(config["library"]), "-Wl,-rpath," + str(config["library"].parent)]
                + config["ldflags"]
                + ["-o", str(binary)]
            )
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            (dest / "compile.stdout.log").write_text(res.stdout)
            (dest / "compile.stderr.log").write_text(res.stderr)
            if res.returncode:
                raise RuntimeError(f"sequential_runner compile failed:\n{res.stderr}")
    prov["consumer_binary_sha256"] = sha(binary)
    return binary, prov


def parity_specs() -> list[dict]:
    specs = []
    # Group A: existing solid fixtures (19/r5-control, 20/native-full-front-chain-r1/r2)
    j19 = read(REPO / "data/jobs/19.part01.ordinary_control.r5.json")
    specs.append(dict(
        number=19, variant_id="r5-control", mode="single",
        fixture="data/fixtures/19.json", component_index=1, expected_input_kind="solid",
        radius_mm=5.0, xsect_type=1, continuity=1, thumbweight=1.0,
        targets=j19["targets"], pairing_status="matched_constraints_different_representation",
    ))
    c20 = read(REPO / "web/data/original-occ/cases/20.json")
    v20 = next(v for v in c20["variants"] if v["id"] == "native-full-front-chain-r1")
    t20 = [target_from_samples(t, i) for i, t in enumerate(v20["operation_targets"])]
    for vid, r in (("native-full-front-chain-r1", 1.0), ("native-full-front-chain-r2", 2.0)):
        specs.append(dict(
            number=20, variant_id=vid, mode="single",
            fixture="data/fixtures/20.json", component_index=1, expected_input_kind="solid",
            radius_mm=r, xsect_type=1, continuity=1, thumbweight=1.0,
            targets=t20, pairing_status="matched_constraints_different_representation",
        ))

    # Group B: Case 04 part02 seamless cylinder (3 variants)
    j04 = read(REPO / "data/jobs/04.part02.ordinary_control.r2.json")
    for vid, r in (("part02-r1", 1.0), ("part02-r2", 2.0), ("part02-r4", 4.0)):
        specs.append(dict(
            number=4, variant_id=vid, mode="single",
            fixture="data/fixtures/04.json", component_index=2, expected_input_kind="solid",
            radius_mm=r, xsect_type=1, continuity=1, thumbweight=1.0,
            targets=j04["targets"], pairing_status="matched_constraints_different_representation",
        ))

    # Group C: Stitched manifold open-shell fixtures (27x6, 28x3, 30x6, 35x2 = 17 variants)
    shell_groups = [
        (27, "data/original-smlib/fixtures/27-part01.fixture.json", [("part01-r0p5", 0.5, 1, 1), ("part01-r1p0", 1.0, 1, 1), ("part01-r2p0", 2.0, 1, 1)]),
        (27, "data/original-smlib/fixtures/27-part02.fixture.json", [("part02-r0p5", 0.5, 1, 1), ("part02-r1p0", 1.0, 1, 1), ("part02-r2p0", 2.0, 1, 1)]),
        (28, "data/original-smlib/fixtures/28-part01.fixture.json", [("part01-r0p5", 0.5, 1, 1), ("part01-r1p0", 1.0, 1, 1), ("part01-r2p0", 2.0, 1, 1)]),
        (30, "data/original-smlib/fixtures/30-part01.fixture.json", [("part01-r0p5", 0.5, 1, 1), ("part01-r1p0", 1.0, 1, 1), ("part01-r2p0", 2.0, 1, 1)]),
        (30, "data/original-smlib/fixtures/30-part02.fixture.json", [("part02-r0p5", 0.5, 1, 1), ("part02-r1p0", 1.0, 1, 1), ("part02-r2p0", 2.0, 1, 1)]),
        (35, "data/original-smlib/fixtures/35-part01.fixture.json", [("default-circle-r13", 13.0, 1, 1), ("internal-c2-circle-r13", 13.0, 1, 2)]),
    ]
    for num, fx_rel, variants in shell_groups:
        oc = read(REPO / f"web/data/original-occ/cases/{num:02d}.json")
        for vid, r, xs, cont in variants:
            v = next(item for item in oc["variants"] if item["id"] == vid)
            targets = [target_from_samples(t, i) for i, t in enumerate(v["operation_targets"])]
            specs.append(dict(
                number=num, variant_id=vid, mode="single",
                fixture=fx_rel, component_index=1, expected_input_kind="sheet",
                radius_mm=r, xsect_type=xs, continuity=cont, thumbweight=1.0,
                targets=targets, pairing_status="matched_exact_operation_input",
            ))

    # Group D: Case 24 2-step sequential fillets (2 variants)
    convex = dict(a=[0.0, 24.0, 16.0], b=[0.0, 0.0, 16.0], anchor=[0.0, 24.0, 16.0])
    concave = dict(a=[0.0, 0.0, 16.0], b=[20.0, 24.0, 16.0], anchor=[20.0, 24.0, 16.0])
    specs.append(dict(
        number=24, variant_id="convex-then-concave-r6", mode="sequential",
        fixture="data/fixtures/24.json", component_index=1, expected_input_kind="solid",
        radius_mm=6.0, xsect_type=1, continuity=1, thumbweight=1.0,
        step1=convex, step2=concave,
        targets=[dict(id="step1-convex", endpoints_world_mm=[convex["a"], convex["b"]]),
                 dict(id="step2-concave", endpoints_world_mm=[concave["a"], concave["b"]])],
        pairing_status="matched_constraints_different_representation",
    ))
    specs.append(dict(
        number=24, variant_id="concave-then-convex-r6", mode="sequential",
        fixture="data/fixtures/24.json", component_index=1, expected_input_kind="solid",
        radius_mm=6.0, xsect_type=1, continuity=1, thumbweight=1.0,
        step1=concave, step2=convex,
        targets=[dict(id="step1-concave", endpoints_world_mm=[concave["a"], concave["b"]]),
                 dict(id="step2-convex", endpoints_world_mm=[convex["a"], convex["b"]])],
        pairing_status="matched_constraints_different_representation",
    ))
    return specs


def run_sequential(job: dict, job_path: Path, run_dir: Path, config: dict) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    write(run_dir / "job.json", job)
    binaries, common_prov = build_common(config)
    seq_bin, seq_prov = build_sequential_runner(config)
    write(run_dir / "binary-provenance.json", seq_prov)
    fixture = read(REPO / job["source_fixture_json"])
    import_dir, importer, _ = import_component(job, fixture, binaries, common_prov, 60)
    write(run_dir / "import.json", importer)
    if not importer["passed"]:
        summary = dict(
            schema_version=1, engine="SMLib", engine_version=config["engine_version"],
            job_id=job["job_id"], job_file=relative(job_path),
            source_brep=job["source_brep"], source_sha256=job["source_sha256"],
            source_fixture_json=job["source_fixture_json"], source_fixture_sha256=job["source_fixture_sha256"],
            component_index=job["component_index"], radius_mm=job["radius_mm"],
            outcome="import_failed", selection_passed=False,
            input_import=importer, execution={"native_call_started": False},
            gates={"native_readback": {"passed": False}},
        )
        write(run_dir / "summary.json", summary)
        return summary

    native_smb = import_dir / "component-1.smb"
    s1, s2 = job["sequential_steps"]["step1"], job["sequential_steps"]["step2"]
    tokens = "\n".join([
        f'RUN_DIR "{relative(run_dir)}"',
        f'INPUT "{relative(native_smb)}"',
        f'RADIUS {job["radius_mm"]}',
        "STEP1 " + " ".join(str(x) for x in (s1["a"] + s1["b"] + s1["anchor"])),
        "STEP2 " + " ".join(str(x) for x in (s2["a"] + s2["b"] + s2["anchor"])),
    ]) + "\n"
    tok_path = run_dir / "sequential.tokens"
    tok_path.write_text(tokens, encoding="utf-8")
    proc = child([str(seq_bin), relative(tok_path)], run_dir, 60, "sequential")
    ex = read(run_dir / "execution.json") if (run_dir / "execution.json").is_file() else {}
    res = read(run_dir / "result.json") if (run_dir / "result.json").is_file() else {}
    rb = read(run_dir / "readback.json") if (run_dir / "readback.json").is_file() else {}
    rstats = res.get("native_stats", {})
    rbstats = rb.get("native_stats", {})
    readback_ok = bool(ex.get("result_readback_raw_status") == 1000 and rbstats.get("valid") and rbstats.get("faces") == rstats.get("faces"))
    kind_ok = bool(rstats.get("valid") and rstats.get("manifold_solid") and rstats.get("material_regions", 0) > 0)
    if proc["return_code"] not in (0, 10) or proc["timeout"]:
        outcome = "native_phase_crash"
    elif not ex.get("native_api_success"):
        outcome = "native_api_failed_candidate"
    elif not kind_ok:
        outcome = "native_quality_failed"
    elif not readback_ok:
        outcome = "native_readback_failed"
    else:
        outcome = "native_candidate"
    summary = dict(
        schema_version=1,
        engine="SMLib",
        engine_version=config["engine_version"],
        job_id=job["job_id"],
        job_file=relative(job_path),
        source_brep=job["source_brep"],
        source_sha256=job["source_sha256"],
        source_fixture_json=job["source_fixture_json"],
        source_fixture_sha256=job["source_fixture_sha256"],
        component_index=job["component_index"],
        radius_mm=job["radius_mm"],
        outcome=outcome,
        selection_passed=bool(ex.get("selection_passed", False)),
        process=proc,
        input_import=importer,
        execution=ex,
        gates={
            "result_kind": {"expected": "solid", "passed": kind_ok},
            "native_readback": {"passed": readback_ok},
        },
        source_feature_passed=False,
    )
    write(run_dir / "summary.json", summary)
    return summary


def main() -> int:
    config = configuration()
    specs = parity_specs()
    out_root = REPO / "runs/smlib-native-parity"
    jobs_dir = REPO / "data/original-smlib/parity-jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for spec in specs:
        n = spec["number"]
        vid = spec["variant_id"]
        job_id = f"parity.{n:02d}.{vid}.smlib"
        case_file = REPO / f"data/original-occ/cases/{n:02d}.json"
        source_brep = REPO / f"data/models/{n:02d}.brep"
        fx_path = REPO / spec["fixture"]
        job = dict(
            job_id=job_id,
            number=n,
            role="original_native_parity",
            original_variant_id=vid,
            original_case_file_sha256=sha(case_file),
            source_brep=relative(source_brep),
            source_sha256=sha(source_brep),
            source_fixture_json=spec["fixture"],
            source_fixture_sha256=sha(fx_path),
            component_index=spec["component_index"],
            expected_input_kind=spec["expected_input_kind"],
            radius_mm=spec["radius_mm"],
            xsect_type=spec["xsect_type"],
            continuity=spec["continuity"],
            thumbweight=spec["thumbweight"],
            targets=spec["targets"],
            pairing_status=spec["pairing_status"],
            runnable_by_selected_edge_runner=True,
            source_feature_passed=False,
        )
        if spec["mode"] == "sequential":
            job["sequential_steps"] = {"step1": spec["step1"], "step2": spec["step2"]}
        job_path = jobs_dir / f"{job_id}.json"
        write(job_path, job)

        run_dir = out_root / job_id
        if run_dir.exists() and (run_dir / "summary.json").is_file():
            summary = read(run_dir / "summary.json")
        else:
            if run_dir.exists():
                import shutil
                shutil.rmtree(run_dir)
            if spec["mode"] == "sequential":
                summary = run_sequential(job, job_path, run_dir, config)
            else:
                cmd = [sys.executable, str(REPO / "adapters/smlib/run.py"), str(job_path), "--output", str(run_dir), "--timeout", "60"]
                res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=False)
                (out_root / f"{job_id}.controller.log").write_text(res.stdout + "\n" + res.stderr, encoding="utf-8")
                summary = read(run_dir / "summary.json") if (run_dir / "summary.json").is_file() else {"outcome": "runner_failed"}

        ex = summary.get("execution", {})
        row = dict(
            number=n,
            variant_id=vid,
            job_id=job_id,
            mode=spec["mode"],
            pairing_status=spec["pairing_status"],
            request_path=relative(job_path),
            run_dir=relative(run_dir),
            summary=relative(run_dir / "summary.json") if (run_dir / "summary.json").is_file() else None,
            outcome=summary.get("outcome"),
            import_passed=bool((summary.get("input_import") or {}).get("passed")),
            selection_passed=bool(summary.get("selection_passed")),
            native_call_started=bool(ex.get("native_call_started")),
            native_api_raw_status=ex.get("native_api_raw_status"),
            native_readback_passed=bool((summary.get("gates") or {}).get("native_readback", {}).get("passed")),
        )
        rows.append(row)
        print(f"{job_id}: outcome={row['outcome']} import={row['import_passed']} sel={row['selection_passed']} api={row['native_api_raw_status']} rb={row['native_readback_passed']}", flush=True)

    index = dict(
        schema_version=1,
        finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        engine="SMLib",
        engine_version=config["engine_version"],
        count=len(rows),
        rows=rows,
    )
    write(out_root / "index.json", index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
