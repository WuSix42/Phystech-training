import glob
import json
import os

BY_YEAR_DIR = os.path.join("work", "by_year")
MERGED_PATH = os.path.join("work", "merged_problems.json")


def main():
    files = sorted(glob.glob(os.path.join(BY_YEAR_DIR, "*.json")))
    merged = []
    seen_ids = set()
    duplicate_ids = 0
    total_clones = 0

    for f in files:
        with open(f, "r", encoding="utf-8") as fp:
            items = json.load(fp)
        for it in items:
            # Ensure required fields
            it["is_primary"] = True
            if "clones" not in it or not isinstance(it["clones"], list):
                it["clones"] = []
            pid = it.get("id")
            if not pid or pid in seen_ids:
                duplicate_ids += 1
                base = pid or f"phystech_{it.get('year')}_p{it.get('problem_number')}"
                suffix = 2
                while f"{base}_{suffix}" in seen_ids:
                    suffix += 1
                pid = f"{base}_{suffix}"
                it["id"] = pid
            seen_ids.add(pid)
            total_clones += len(it["clones"])
            merged.append(it)

    with open(MERGED_PATH, "w", encoding="utf-8") as fp:
        json.dump(merged, fp, ensure_ascii=False, indent=2)

    print(f"Merged {len(files)} year files into {MERGED_PATH}")
    print(f"Unique primary problems: {len(merged)}")
    print(f"Total clones:            {total_clones}")
    print(f"Total problems overall:  {len(merged) + total_clones}")
    if duplicate_ids:
        print(f"Disambiguated duplicate/missing IDs: {duplicate_ids}")


if __name__ == "__main__":
    main()
