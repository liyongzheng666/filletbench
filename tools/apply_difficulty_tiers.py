#!/usr/bin/env python3
"""Apply canonical 低/中/高 difficulty tiers from data/difficulty-tiers.json to all published web data."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    registry = read(ROOT / "data/difficulty-tiers.json")
    tier_map = registry["cases"]

    # 1. Update Page 1 original-occ catalog.json and all 34 case files
    cat_path = WEB / "data/original-occ/catalog.json"
    cat = read(cat_path)
    counts = {"low": 0, "medium": 0, "high": 0}
    for row in cat["cases"]:
        key = str(row["number"])
        info = tier_map[key]
        row["difficulty"] = info["tier"]
        row["difficulty_label"] = info["label"]
        row["difficulty_full_label"] = info["full_label"]
        row["difficulty_reason"] = info["reason"]
        counts[info["tier"]] += 1

        cpath = WEB / row["data"]
        cdata = read(cpath)
        cdata["difficulty"] = info["tier"]
        cdata["difficulty_label"] = info["label"]
        cdata["difficulty_full_label"] = info["full_label"]
        cdata["difficulty_reason"] = info["reason"]
        write(cpath, cdata)

    cat["tier_counts"] = counts
    write(cat_path, cat)

    # 2. Update Page 1 historical comparison catalog.json (if present)
    comp_cat_path = WEB / "data/catalog.json"
    if comp_cat_path.is_file():
        comp_cat = read(comp_cat_path)
        for row in comp_cat.get("cases", []):
            key = str(row.get("number"))
            if key in tier_map:
                info = tier_map[key]
                row["difficulty"] = info["tier"]
                row["difficulty_label"] = info["label"]
                row["difficulty_full_label"] = info["full_label"]
                row["difficulty_reason"] = info["reason"]
        write(comp_cat_path, comp_cat)

    # 3. Export Page 2 JS bundle without touching frozen snapshot.js
    out_js = WEB / "experiments/dual-kernel-eval/difficulty-tiers.js"
    encoded = json.dumps(registry, ensure_ascii=False, separators=(",", ":"))
    out_js.write_text(f"window.FilletBenchDifficultyTiers={encoded};\n", encoding="utf-8")
    print("Applied difficulty tiers:", counts, "->", out_js.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
