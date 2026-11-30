import glob
import json
import os

FIXES_DIR = os.path.join("work", "qa_recheck_fixes")
FINAL_DB_PATH = os.path.join("work", "final_database.json")
RECHECK2_PATH = os.path.join("work", "qa_recheck_batch2.json")


def clean_opt(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def main():
    fixes_map = {}
    for fpath in sorted(glob.glob(os.path.join(FIXES_DIR, "*.json"))):
        with open(fpath, "r", encoding="utf-8") as fp:
            for it in json.load(fp):
                fixes_map[it["qa_id"]] = it

    with open(FINAL_DB_PATH, "r", encoding="utf-8") as fp:
        db = json.load(fp)

    applied = 0
    recheck = []

    for p_idx, p in enumerate(db):
        pid = p.get("id") or f"primary_{p_idx}"
        if pid in fixes_map:
            fx = fixes_map[pid]
            p["statement"] = fx["statement"].strip()
            p["solution"] = clean_opt(fx["solution"])
            p["answer"] = clean_opt(fx["answer"])
            applied += 1
            recheck.append({
                "qa_id": pid,
                "year": p["year"],
                "stage": p["stage"],
                "grade": p["grade"],
                "variant": p["variant"],
                "problem_number": p["problem_number"],
                "statement": p["statement"],
                "solution": p["solution"],
                "answer": p["answer"],
            })

        for c_idx, c in enumerate(p.get("clones") or []):
            cid = c.get("id")
            qa_id = cid if cid else f"{pid}__clone_{c_idx}"
            if qa_id in fixes_map:
                fx = fixes_map[qa_id]
                c["statement"] = fx["statement"].strip()
                c["solution"] = clean_opt(fx["solution"])
                c["answer"] = clean_opt(fx["answer"])
                applied += 1
                recheck.append({
                    "qa_id": qa_id,
                    "year": c["year"],
                    "stage": c["stage"],
                    "grade": c["grade"],
                    "variant": c["variant"],
                    "problem_number": c["problem_number"],
                    "statement": c["statement"],
                    "solution": c["solution"],
                    "answer": c["answer"],
                })

    with open(FINAL_DB_PATH, "w", encoding="utf-8") as fp:
        json.dump(db, fp, ensure_ascii=False, indent=2)
    with open(RECHECK2_PATH, "w", encoding="utf-8") as fp:
        json.dump(recheck, fp, ensure_ascii=False, indent=2)

    print(f"Applied {applied} recheck fixes (expected {len(fixes_map)}).")


if __name__ == "__main__":
    main()
