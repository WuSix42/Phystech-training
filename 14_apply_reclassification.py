import json
from collections import Counter
from pathlib import Path

DB_PATH = Path("work/final_database.json")
RESULTS_PATH = Path("work/reclassify_results.json")
TAXONOMY_PATH = Path("work/valid_taxonomy.json")

TECH_TOKENS = (
    "восстановлен",
    "1992",
    "разное",
    "без подтемы",
    "прочее",
    "пустое условие",
    "без темы",
)


def is_technical(subtopic: str | None) -> bool:
    if not subtopic or not isinstance(subtopic, str) or len(subtopic.strip()) < 3:
        return True
    low = subtopic.strip().lower()
    return any(tok in low for tok in TECH_TOKENS)


def main():
    with open(DB_PATH, "r", encoding="utf-8") as f:
        db = json.load(f)
    with open(RESULTS_PATH, "r", encoding="utf-8") as f:
        results = json.load(f)
    with open(TAXONOMY_PATH, "r", encoding="utf-8") as f:
        taxonomy = json.load(f)

    original_ids = [p["id"] for p in db]
    original_id_set = set(original_ids)
    res_map = {r["id"]: r for r in results}

    applied = 0
    for p in db:
        pid = p["id"]
        r = res_map.get(pid)
        if r and r.get("changed"):
            t = r["topic"]
            st = r["subtopic"]
            d = r["difficulty"]
            assert t in taxonomy and st in taxonomy[t], f"Invalid taxonomy for {pid}: {t} / {st}"
            assert isinstance(d, int) and 1 <= d <= 10, f"Invalid difficulty for {pid}: {d}"
            p["topic"] = t
            p["subtopic"] = st
            p["difficulty"] = d
            applied += 1

    # Verify IDs unchanged
    after_id_set = {p["id"] for p in db}
    assert after_id_set == original_id_set and len(db) == len(original_ids), "ID set mismatch!"

    # Verify zero technical subtopics and all topics/subtopics are valid
    tech_left = []
    invalid_tax = []
    for p in db:
        t = p.get("topic")
        st = p.get("subtopic")
        if is_technical(st):
            tech_left.append((p["id"], t, st))
        if t not in taxonomy or st not in taxonomy[t]:
            invalid_tax.append((p["id"], t, st))

    assert not tech_left, f"Technical subtopics still remain: {tech_left}"
    assert not invalid_tax, f"Invalid taxonomy entries remain: {invalid_tax}"

    # Sort by topic -> subtopic -> difficulty (asc) -> year
    db.sort(
        key=lambda p: (
            p.get("topic") or "",
            p.get("subtopic") or "",
            p.get("difficulty") if isinstance(p.get("difficulty"), int) else 99,
            p.get("year") if isinstance(p.get("year"), int) else 9999,
            p.get("id") or "",
        )
    )

    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)

    topic_counts = Counter(p["topic"] for p in db)
    print(f"Applied {applied} reclassification updates to {DB_PATH}")
    print("Technical subtopics remaining: 0")
    print(f"Total problems: {len(db)} (all IDs preserved, sorted by topic -> subtopic -> difficulty -> year)")
    print("\nFinal distribution by topic:")
    for t, cnt in sorted(topic_counts.items()):
        print(f"  {t}: {cnt}")


if __name__ == "__main__":
    main()
