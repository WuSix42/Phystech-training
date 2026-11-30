import glob
import json
import os

ISSUES_PATH = os.path.join("work", "qa_issues.json")
FIXES_DIR = os.path.join("work", "qa_fixes")
FINAL_DB_PATH = os.path.join("work", "final_database.json")
RECHECK_PATH = os.path.join("work", "qa_recheck_batch.json")


def clean_opt(val):
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def main():
    with open(ISSUES_PATH, "r", encoding="utf-8") as fp:
        issues = json.load(fp)
    issue_ids = {x["qa_id"] for x in issues}

    fixes_map = {}
    for fpath in sorted(glob.glob(os.path.join(FIXES_DIR, "*.json"))):
        with open(fpath, "r", encoding="utf-8") as fp:
            items = json.load(fp)
        for it in items:
            fixes_map[it["qa_id"]] = it

    missing = issue_ids - set(fixes_map.keys())
    if missing:
        raise RuntimeError(f"Missing fixes for {len(missing)} qa_ids: {sorted(missing)[:10]}")

    with open(FINAL_DB_PATH, "r", encoding="utf-8") as fp:
        db = json.load(fp)

    applied = 0
    recheck = []

    for p_idx, p in enumerate(db):
        pid = p.get("id") or f"primary_{p_idx}"
        if pid in fixes_map:
            fx = fixes_map[pid]
            p["year"] = fx["year"]
            p["stage"] = fx["stage"]
            p["grade"] = fx["grade"]
            p["variant"] = fx["variant"]
            p["problem_number"] = fx["problem_number"]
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
                "statement": p.get("statement") or "",
                "solution": p["solution"],
                "answer": p["answer"],
            })

        for c_idx, c in enumerate(p.get("clones") or []):
            cid = c.get("id")
            qa_id = cid if cid else f"{pid}__clone_{c_idx}"
            if qa_id in fixes_map:
                fx = fixes_map[qa_id]
                c["year"] = fx["year"]
                c["stage"] = fx["stage"]
                c["grade"] = fx["grade"]
                c["variant"] = fx["variant"]
                c["problem_number"] = fx["problem_number"]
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
                    "statement": c.get("statement") or "",
                    "solution": c["solution"],
                    "answer": c["answer"],
                })

    with open(FINAL_DB_PATH, "w", encoding="utf-8") as fp:
        json.dump(db, fp, ensure_ascii=False, indent=2)

    with open(RECHECK_PATH, "w", encoding="utf-8") as fp:
        json.dump(recheck, fp, ensure_ascii=False, indent=2)

    print(f"Applied {applied} fixes to {FINAL_DB_PATH}")
    print(f"Saved {len(recheck)} records to {RECHECK_PATH} for Stage 3.3 recheck")

    for p in db:
        if p.get("id") == "phystech_1989_fin_11_v8_p3":
            print("\n=== 1989, Билет №8, № 3 ===")
            print(json.dumps({
                "id": p.get("id"),
                "year": p.get("year"),
                "variant": p.get("variant"),
                "problem_number": p.get("problem_number"),
                "statement": p.get("statement"),
                "solution": p.get("solution"),
                "answer": p.get("answer"),
            }, ensure_ascii=False, indent=2))
            break


if __name__ == "__main__":
    main()
