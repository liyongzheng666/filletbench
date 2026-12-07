from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
EVAL_DIR = WEB / "experiments" / "dual-kernel-eval"


def load_window_json(path: Path, prefix: str) -> dict:
    text = path.read_text(encoding="utf-8").strip()
    if not text.startswith(prefix):
        raise AssertionError(f"{path.name} does not start with {prefix!r}")
    payload = text[len(prefix):].rstrip().rstrip(";")
    return json.loads(payload)


class ViewerUIContractTests(unittest.TestCase):
    def test_original_occ_cases_have_clean_metrics_and_case_specific_questions(self) -> None:
        cases_dir = WEB / "data" / "original-occ" / "cases"
        case_files = sorted(cases_dir.glob("*.json"))
        self.assertEqual(len(case_files), 34)
        self.assertFalse((cases_dir / "32.json").exists())
        boilerplate = "查看原版输入几何及当前 OCC 与 SMLib 真实运行结果。"
        for path in case_files:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotEqual(
                data.get("question", "").strip(),
                boilerplate,
                f"{path.name} still has generic boilerplate question",
            )
            self.assertTrue(
                bool(data.get("question", "").strip()),
                f"{path.name} has empty question",
            )
            for variant in data.get("variants", []):
                for stage in ("input", "occt", "smlib"):
                    metrics = (variant.get(stage) or {}).get("metrics") or {}
                    self.assertNotIn("null", metrics, f"{path.name} {variant.get('id')} {stage} has 'null' key")
                    self.assertNotIn("None", metrics, f"{path.name} {variant.get('id')} {stage} has 'None' key")

    def test_task_figures_case36_targets_and_case11_camera(self) -> None:
        tf_path = EVAL_DIR / "task-figures.js"
        data = load_window_json(tf_path, "window.FilletBenchTaskFigures=")
        figures = data["figures"]
        case36_keys = [k for k in figures if k.startswith("36/")]
        self.assertEqual(len(case36_keys), 5)
        for key in case36_keys:
            self.assertGreater(
                len(figures[key].get("targets", [])),
                0,
                f"Case 36 figure {key} has empty targets",
            )
        cameras = data.get("cameras", {})
        self.assertIn("11", cameras)
        self.assertEqual(len(cameras["11"]["screen_up"]), 3)

    def test_plan_reviews_cover_all_planning_only_slots_without_private_paths(self) -> None:
        snapshot = load_window_json(EVAL_DIR / "snapshot.js", "window.FilletBenchEvalSnapshot=")
        reviews_text = (EVAL_DIR / "plan-reviews.js").read_text(encoding="utf-8")
        self.assertNotIn("/Users/", reviews_text)
        reviews = load_window_json(EVAL_DIR / "plan-reviews.js", "window.FilletBenchPlanReviews=")
        items = reviews["items"]

        planning_keys = set()
        for case in snapshot["cases"]:
            for variant in case["variants"]:
                for kernel in ("OCC", "SMLib"):
                    if variant[kernel].get("lane") == "planning_only":
                        planning_keys.add(f"{case['number']}/{variant['id']}/{kernel}")

        self.assertEqual(len(planning_keys), 87)
        self.assertEqual(set(items.keys()), planning_keys)
        for key, item in items.items():
            self.assertIn(item.get("verdict"), {"aligned", "conditional", "incorrect"}, key)
            self.assertTrue(item.get("verdict_label"), key)
            self.assertFalse(item.get("geometry_score_admitted", True), key)

    def test_case05_readback_assets_exist_and_are_sanitized(self) -> None:
        rec_dir = EVAL_DIR / "followups" / "case05-r5"
        rec_path = rec_dir / "record.js"
        self.assertTrue(rec_path.exists())
        text = rec_path.read_text(encoding="utf-8")
        self.assertNotIn("/Users/", text)
        record = load_window_json(rec_path, "window.FilletBenchCase05Readback=")
        self.assertEqual(record["case"], 5)
        self.assertEqual(record["variant"], "part01-r5")
        self.assertEqual(len(record["rows"]), 3)
        for key in ("beforeMesh", "afterMesh"):
            mesh_file = rec_dir / f"{record[key]}.js"
            self.assertTrue(mesh_file.exists(), f"Missing {mesh_file.name}")
            self.assertNotIn("/Users/", mesh_file.read_text(encoding="utf-8"))

    def test_pages_link_new_assets_and_shared_controls(self) -> None:
        page1 = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="evalLink"', page1)
        self.assertIn('id="benchVerdictBanner"', page1)
        self.assertIn('id="h2hTierMatrix"', page1)
        self.assertIn('id="h2hVariantSection"', page1)
        self.assertIn('followups/h2h-eval/record.js', page1)
        self.assertIn('79/103 (76.7%)', page1)
        self.assertIn('64/100 (64.0%)', page1)
        self.assertIn('id="toggleSeriesButton"', page1)
        self.assertIn('experiments/dual-kernel-eval/task-figures.js', page1)
        for filter_key in ('data-filter="all"', 'data-filter="dual"', 'data-filter="failed"', 'data-filter="composition"'):
            self.assertIn(filter_key, page1)

        page2 = (EVAL_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="benchmarkLink"', page2)
        self.assertIn('id="caseSearch"', page2)
        self.assertIn('id="caseList"', page2)
        self.assertIn('id="case05-readback"', page2)
        self.assertIn('plan-reviews.js', page2)
        self.assertIn('followups/case05-r5/record.js', page2)
        self.assertIn('followups/smlib-parity/record.js', page2)
        self.assertIn('data-filter="smlib_parity"', page2)
        reader_js = (EVAL_DIR / "reader.js").read_text(encoding="utf-8")
        self.assertIn('h2h-takeaways', reader_js)
        self.assertIn('h2h-native-callout', reader_js)
        for script_src in re.findall(r'src="([^"]+)"', page2):
            clean = script_src.split("?", 1)[0]
            self.assertTrue((EVAL_DIR / clean).exists(), f"Missing script referenced in Page 2: {clean}")

    def test_smlib_parity_covers_all_55_slots_and_meshes_exist(self) -> None:
        parity_dir = EVAL_DIR / "followups" / "smlib-parity"
        rec_path = parity_dir / "record.js"
        self.assertTrue(rec_path.exists())
        text = rec_path.read_text(encoding="utf-8")
        self.assertNotIn("/Users/", text)
        record = load_window_json(rec_path, "window.FilletBenchSmlibParity=")
        self.assertEqual(record["count"], 55)
        self.assertEqual(len(record["items"]), 55)
        for key, item in record["items"].items():
            for field in ("beforeMesh", "resultMesh"):
                mesh_id = item.get(field)
                if mesh_id:
                    mesh_file = parity_dir / f"{mesh_id}.js"
                    self.assertTrue(mesh_file.exists(), f"{key} missing {mesh_file.name}")
                    self.assertNotIn("/Users/", mesh_file.read_text(encoding="utf-8"))

    def test_no_legacy_codename_remains_in_public_site_or_docs(self) -> None:
        legacy = "ast" + "ra"
        targets = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *(WEB).rglob("*")]
        for path in targets:
            if not path.is_file() or "mesh-assets" in path.parts:
                continue
            self.assertNotIn(legacy, path.name.lower(), f"Legacy name in path: {path}")
            if path.suffix in {".html", ".js", ".css", ".md"}:
                if path.parent.name in {"smlib-parity", "case17-r8", "case05-r5"} and path.name != "record.js":
                    continue
                self.assertNotIn(legacy, path.read_text(encoding="utf-8", errors="ignore").lower(), f"Legacy name in {path}")

    def test_difficulty_tiers_cover_all_34_cases_across_both_pages(self) -> None:
        reg = json.loads((ROOT / "data/difficulty-tiers.json").read_text(encoding="utf-8"))
        self.assertEqual(reg["counts"], {"low": 9, "medium": 13, "high": 12})
        self.assertEqual(len(reg["cases"]), 34)
        cat = json.loads((WEB / "data/original-occ/catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(cat["tier_counts"], {"low": 9, "medium": 13, "high": 12})
        page2_tiers = load_window_json(EVAL_DIR / "difficulty-tiers.js", "window.FilletBenchDifficultyTiers=")
        self.assertEqual(page2_tiers["counts"], {"low": 9, "medium": 13, "high": 12})
        for row in cat["cases"]:
            key = str(row["number"])
            expected = reg["cases"][key]
            self.assertEqual(row.get("difficulty"), expected["tier"])
            self.assertEqual(row.get("difficulty_label"), expected["label"])
            self.assertTrue(row.get("difficulty_reason"))
            cdata = json.loads((WEB / row["data"]).read_text(encoding="utf-8"))
            self.assertEqual(cdata.get("difficulty"), expected["tier"])
            self.assertEqual(page2_tiers["cases"][key]["tier"], expected["tier"])
        for html_path in (WEB / "index.html", EVAL_DIR / "index.html"):
            html = html_path.read_text(encoding="utf-8")
            for tier_key in ('data-tier="low"', 'data-tier="medium"', 'data-tier="high"'):
                self.assertIn(tier_key, html, f"{html_path} missing {tier_key}")

    def test_h2h_eval_assets_and_audit_fixes_are_sanitized(self) -> None:
        h2h_dir = EVAL_DIR / "followups" / "h2h-eval"
        rec_path = h2h_dir / "record.js"
        self.assertTrue(rec_path.exists())
        text = rec_path.read_text(encoding="utf-8")
        self.assertNotIn("/Users/", text)
        record = load_window_json(rec_path, "window.FilletBenchHeadToHead=")
        fixes = record.get("auditFixes") or {}
        self.assertIn("15/part01-r5/SMLib", fixes)
        self.assertEqual(fixes["15/part01-r5/SMLib"]["tone"], "fail")
        self.assertIn("26/part01-r10/SMLib", fixes)
        self.assertGreaterEqual(len(record.get("rounds") or []), 1)
        occ_brep_total = 0
        occ_step_drops = 0
        for rnd in record["rounds"]:
            ag = (rnd.get("contestants") or {}).get("antigravity-high") or {}
            occ_bk = (ag.get("byKernel") or {}).get("OCC") or {}
            occ_brep_total += occ_bk.get("nativeBrepPassed", 0)
            occ_step_drops += occ_bk.get("stepOnlyDrops", 0)
            for c_info in (rnd.get("contestants") or {}).values():
                for item in (c_info.get("items") or {}).values():
                    mesh_id = item.get("resultMesh")
                    if mesh_id:
                        mesh_file = h2h_dir / f"{mesh_id}.js"
                        self.assertTrue(mesh_file.exists(), f"Missing {mesh_file.name}")
                        self.assertNotIn("/Users/", mesh_file.read_text(encoding="utf-8"))
        self.assertEqual(occ_brep_total, 79)
        self.assertEqual(occ_step_drops, 26)


if __name__ == "__main__":
    unittest.main()
