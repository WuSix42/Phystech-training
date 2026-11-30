import glob
import json
import os
from collections import Counter

BATCH_DIR = os.path.join("work", "qa_batches")
REPORTS_DIR = os.path.join("work", "qa_reports")
ISSUES_PATH = os.path.join("work", "qa_issues.json")


def main():
    batch_files = sorted(glob.glob(os.path.join(BATCH_DIR, "batch_*.json")))
    batch_map = {}
    for bf in batch_files:
        with open(bf, "r", encoding="utf-8") as fp:
            for item in json.load(fp):
                batch_map[item["qa_id"]] = item

    report_files = sorted(glob.glob(os.path.join(REPORTS_DIR, "batch_*.json")))
    status_counts = Counter()
    issues = []
    seen_qa_ids = set()

    for rf in report_files:
        with open(rf, "r", encoding="utf-8") as fp:
            rep = json.load(fp)
        for entry in rep:
            qid = entry["qa_id"]
            seen_qa_ids.add(qid)
            st = entry["status"]
            status_counts[st] += 1
            if st != "OK":
                orig = batch_map.get(qid, {})
                issues.append({
                    "qa_id": qid,
                    "status": st,
                    "reason": entry.get("reason", ""),
                    "id": orig.get("id"),
                    "is_clone": orig.get("is_clone"),
                    "primary_id": orig.get("primary_id"),
                    "clone_index": orig.get("clone_index"),
                    "year": orig.get("year"),
                    "stage": orig.get("stage"),
                    "grade": orig.get("grade"),
                    "variant": orig.get("variant"),
                    "problem_number": orig.get("problem_number"),
                    "statement": orig.get("statement"),
                    "solution": orig.get("solution"),
                    "answer": orig.get("answer"),
                })

    with open(ISSUES_PATH, "w", encoding="utf-8") as fp:
        json.dump(issues, fp, ensure_ascii=False, indent=2)

    print(f"Total records in batches: {len(batch_map)}")
    print(f"Total records in reports: {len(seen_qa_ids)}")
    print("Status breakdown:")
    for k, v in sorted(status_counts.items()):
        print(f"  {k}: {v}")
    print(f"Saved {len(issues)} issues to {ISSUES_PATH}")

    by_year_status = Counter((x["year"], x["status"]) for x in issues)
    print("\nIssues by (year, status) [non-OK]:")
    for (yr, st), cnt in sorted(by_year_status.items(), key=lambda x: (str(x[0][0]), x[0][1])):
        print(f"  {yr} | {st}: {cnt}")


if __name__ == "__main__":
    main()
