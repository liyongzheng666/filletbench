"""Keep the first-round public claims bound to the recorded model and tasks."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import unittest


WEB = Path(__file__).resolve().parents[1] / "web"
EXPERIMENT = WEB / "experiments/dual-kernel-eval"


class DualKernelEvalSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (EXPERIMENT / "snapshot.js").read_text()
        prefix = "window.FilletBenchEvalSnapshot="
        assert source.startswith(prefix) and source.endswith(";\n")
        cls.snapshot = json.loads(source[len(prefix):-2])
        cls.views = {(c["number"], v["id"]): v for c in cls.snapshot["cases"] for v in c["variants"]}

    def test_frozen_scope_and_paired_executions(self):
        self.assertEqual((self.snapshot["model"], self.snapshot["effort"]), ("cad-agent", "medium"))
        self.assertEqual(self.snapshot["fingerprints"]["results"],
                         "9e329ec2b9b3581f368dda859772d03b9c87140e4f203b0ea43e289e040a1dd1")
        self.assertEqual(len(self.snapshot["cases"]), 34)
        self.assertEqual(sum(len(c["variants"]) for c in self.snapshot["cases"]), 135)
        self.assertEqual(len(self.views), 135)
        counts = Counter()
        shared = []
        for v in self.views.values():
            for kernel in ("OCC", "SMLib"):
                slot = v[kernel]
                counts["native_operation" if slot["native"] else slot["outcome"]] += 1
                if slot["lane"] in {"planning_only", "input_only"}:
                    self.assertFalse(slot["result"])
            if all(v[k]["lane"] == "native" and v[k]["native"] for k in ("OCC", "SMLib")):
                shared.append(v)
        self.assertEqual(counts, {"native_operation": 177, "explicit_candidate": 4,
                                  "plan_submitted_ungraded": 87, "input_only": 2})
        self.assertEqual(len(shared), 74)
        self.assertEqual(sum(v["OCC"]["target"] and v["SMLib"]["target"] for v in shared), 55)

    def test_representation_and_followup_boundaries(self):
        r34 = self.views[34, "native-circle-control"]
        self.assertNotEqual(r34["OCC"]["expectedRadii"], r34["SMLib"]["expectedRadii"])
        self.assertEqual(r34["OCC"]["expectedRadii"], r34["SMLib"]["expectedRadii"][::-1])
        for k in ("OCC", "SMLib"):
            self.assertEqual(self.views[17, "cap-r8"][k]["outcome"], "plan_submitted_ungraded")
        self.assertNotIn("通过", self.views[11, "part01-r1"]["label"])
        self.assertNotIn("未全过", self.views[20, "patch-yes"]["label"])

    def test_reachable_3d_assets(self):
        referenced = set()
        for v in self.views.values():
            referenced.add(v["base"])
            for k in ("OCC", "SMLib"):
                referenced.update(x for x in (v[k]["input"], v[k]["result"]) if x)
        self.assertEqual(referenced, {p.stem for p in (EXPERIMENT / "mesh-assets").glob("*.js")})

    def test_task_figures_and_local_reference_mapping_follow_the_snapshot(self):
        data = json.loads((EXPERIMENT / "task-figures.js").read_text().removeprefix(
            "window.FilletBenchTaskFigures=").removesuffix(";\n"))
        self.assertEqual(set(data["figures"]), {f"{n}/{key}" for n, key in self.views})
        self.assertTrue(all(f["edges"] or f["faces"] for f in data["figures"].values()))
        for number, ref in data["references"].items():
            original = json.loads((WEB / f"data/original-occ/cases/{int(number):02}.json").read_text())
            self.assertEqual((ref["id"], ref["hash"]), (original["id"], original["reference"]["expected_pdf_sha256"]))

    def test_r8_followup_is_separate_and_contains_both_measured_results(self):
        directory = EXPERIMENT / "followups/case17-r8"
        record = json.loads((directory / "record.js").read_text().removeprefix("window.FilletBenchCap17Followup=").removesuffix(";\n"))
        first = self.views[record["case"], record["variant"]]
        self.assertFalse(record["inFirstRound"])
        self.assertEqual(record["firstRoundSha256"], self.snapshot["fingerprints"]["results"])
        for kernel, field in (("OCC", "occMesh"), ("SMLib", "smlibMesh")):
            self.assertEqual(first[kernel]["lane"], "planning_only")
            self.assertIsNone(first[kernel]["result"])
            self.assertEqual(first[kernel]["sourceHash"], record["sourceSha256"])
            key = record[field]
            script = (directory / f"{key}.js").read_text()
            payload = script.removeprefix(f'window.FilletBench3D.receiveMesh("{key}",').removesuffix(");\n")
            self.assertEqual(hashlib.sha256(payload.encode()).hexdigest()[:24], key)
            mesh = json.loads(payload)
            self.assertTrue(mesh["triangles"])
            if kernel == "OCC":
                arc, = mesh["fault_edges"]
                self.assertTrue(all(abs(pt[0] - record["stopX"]) < 1e-6 for pt in arc["points"]))
        self.assertEqual((record["rightInside"], record["rightProbeCount"]), (45, 45))
        self.assertGreater(record["smlibX"][1], record["stopX"])
