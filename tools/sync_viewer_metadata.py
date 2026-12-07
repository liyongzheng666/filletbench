"""Clean published viewer metadata without altering frozen source BREP or hash-locked assets.

1. Remove bogus `"null"` / `"None"` / `""` keys from published OCCT/SMLib `metrics`.
2. Restore case-specific geometric `question` text from `web/data/cases/*.json`
   where `web/data/original-occ` currently carries the generic boilerplate string.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
BOILERPLATE = "沿用原版基础几何、原选边／选面和原参数，分开核对实际操作输入与处理结果。"
CASE32_QUESTION = "原文第 75 章关于截面平面与参数脊线的纯理论说明页，无独立三维几何模型或圆角算例。"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clean_metrics(record: dict) -> int:
    removed = 0
    metrics = record.get("metrics")
    if isinstance(metrics, dict):
        for bad_key in ("null", "None", ""):
            if bad_key in metrics:
                del metrics[bad_key]
                removed += 1
    return removed


def main() -> int:
    catalog_path = WEB / "data/original-occ/catalog.json"
    catalog = read_json(catalog_path)
    comp_questions = {}
    for comp_file in sorted((WEB / "data/cases").glob("*.json")):
        comp = read_json(comp_file)
        if comp.get("number") is not None and comp.get("question"):
            comp_questions[int(comp["number"])] = comp["question"]

    removed_keys = 0
    updated_questions = 0
    catalog_changed = False

    for entry in catalog["cases"]:
        num = int(entry["number"])
        case_path = WEB / (entry.get("data") or f"data/original-occ/cases/{num:02d}.json")
        case_data = read_json(case_path)
        case_changed = False

        # 1. Strip bogus metric keys
        for variant in case_data.get("variants", []):
            for engine in ("occt", "smlib"):
                rec = variant.get(engine)
                if isinstance(rec, dict):
                    n = clean_metrics(rec)
                    if n:
                        removed_keys += n
                        case_changed = True

        # 2. Restore case-specific question
        target_q = CASE32_QUESTION if num == 32 else comp_questions.get(num)
        if target_q:
            if case_data.get("question") == BOILERPLATE:
                case_data["question"] = target_q
                case_changed = True
                updated_questions += 1
            if entry.get("question") == BOILERPLATE:
                entry["question"] = target_q
                catalog_changed = True

        if case_changed:
            write_json(case_path, case_data)

    if catalog_changed:
        write_json(catalog_path, catalog)

    # Also clean comparison series metrics just in case
    for comp_file in sorted((WEB / "data/cases").glob("*.json")):
        comp = read_json(comp_file)
        changed = False
        for variant in comp.get("variants", []):
            for engine in ("occt", "smlib"):
                rec = variant.get(engine)
                if isinstance(rec, dict):
                    n = clean_metrics(rec)
                    if n:
                        removed_keys += n
                        changed = True
        if changed:
            write_json(comp_file, comp)

    print(f"Cleaned {removed_keys} bogus metric keys; restored {updated_questions} case questions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
