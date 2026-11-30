import json
import os

FINAL_DB_PATH = os.path.join("work", "final_database.json")
BATCH_DIR = os.path.join("work", "qa_batches")
REPORTS_DIR = os.path.join("work", "qa_reports")
BATCH_SIZE = 25


def main():
    os.makedirs(BATCH_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    with open(FINAL_DB_PATH, "r", encoding="utf-8") as fp:
        db = json.load(fp)

    flat = []
    for p_idx, p in enumerate(db):
        pid = p.get("id") or f"primary_{p_idx}"
        flat.append({
            "qa_id": pid,
            "id": p.get("id"),
            "is_clone": False,
            "primary_id": pid,
            "clone_index": None,
            "year": p.get("year"),
            "stage": p.get("stage"),
            "grade": p.get("grade"),
            "variant": p.get("variant"),
            "problem_number": p.get("problem_number"),
            "statement": p.get("statement") or "",
            "solution": p.get("solution"),
            "answer": p.get("answer"),
        })
        for c_idx, c in enumerate(p.get("clones") or []):
            cid = c.get("id")
            qa_id = cid if cid else f"{pid}__clone_{c_idx}"
            flat.append({
                "qa_id": qa_id,
                "id": cid,
                "is_clone": True,
                "primary_id": pid,
                "clone_index": c_idx,
                "year": c.get("year"),
                "stage": c.get("stage"),
                "grade": c.get("grade"),
                "variant": c.get("variant"),
                "problem_number": c.get("problem_number"),
                "statement": c.get("statement") or "",
                "solution": c.get("solution"),
                "answer": c.get("answer"),
            })

    batches = [flat[i:i + BATCH_SIZE] for i in range(0, len(flat), BATCH_SIZE)]
    for b_idx, batch in enumerate(batches, start=1):
        out_path = os.path.join(BATCH_DIR, f"batch_{b_idx:02d}.json")
        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(batch, fp, ensure_ascii=False, indent=2)

    print(f"Total records: {len(flat)}")
    print(f"Created {len(batches)} batches of up to {BATCH_SIZE} in {BATCH_DIR}/")


if __name__ == "__main__":
    main()
