import glob
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

DB_PATH = Path("work/final_database.json")
MERGED_PATH = Path("work/merged_problems.json")
BATCHES_DIR = Path("work/batches")
QA_ISSUES_PATH = Path("work/qa_issues.json")
QA_FIXES_DIR = Path("work/qa_fixes")
QA_RECHECK_FIXES_DIR = Path("work/qa_recheck_fixes")

SUSPECTS_OUT = Path("work/reclassify_suspects.json")
TAXONOMY_OUT = Path("work/valid_taxonomy.json")

TECH_SUBTOPIC_TOKENS = (
    "восстановлен",
    "1992",
    "разное",
    "без подтемы",
    "прочее",
    "пустое условие",
    "без темы",
)

TOPIC_HEURISTICS = [
    (
        "heur_planimetry_in_non_geom",
        lambda t: t not in ("Планиметрия", "Стереометрия"),
        re.compile(
            r"треугольник|окружност|касательн(?!\w*\s+к\s+график)|хорд|трапец|"
            r"параллелограмм|ромб|медиан|биссектрис|вписанн|описанн|четыр[её]хугольник",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_stereometry_in_non_stereo",
        lambda t: t != "Стереометрия",
        re.compile(
            r"пирамид|призм|тетраэдр|сфер|\bшар[ауеом]*\b|конус|цилиндр|"
            r"многогранник|двугранн|\bгран[ьиейям]+\b|\bребр[аоуеё]*\b|\bобъ?[её]м",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_param_in_non_param",
        lambda t: t != "Задачи с параметром",
        re.compile(
            r"параметр|все\s+значения\s+\$?a\$?|все\s+значения\s+параметра|"
            r"при\s+каких\s+значениях\s+\$?a\$?",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_number_theory_in_non_nt",
        lambda t: t != "Теория чисел",
        re.compile(
            r"целых\s+числах|натуральных\s+числах|прост(?:ое|ые|ых)\s+чис|"
            r"делится\s+на|остаток\s+от\s+деления|\bНОД\b|\bНОК\b|взаимно\s+прост",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_combinatorics_in_non_comb",
        lambda t: t != "Комбинаторика и логика",
        re.compile(
            r"сколькими\s+способами|турнир|шахматн|раскрас|вероятност|"
            r"\bграф(?:а|е|ом|у|ов|ам|ами|ах)?\b|клетк",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_trig_in_non_trig_geom",
        lambda t: t not in ("Тригонометрия", "Планиметрия", "Стереометрия"),
        re.compile(r"\\(?:sin|cos|tg|ctg|arcsin|arccos)\b"),
    ),
    (
        "heur_progressions_in_non_prog",
        lambda t: t != "Прогрессии и текстовые задачи",
        re.compile(
            r"прогресси|велосипедист|пешеход|сплав|раствор|"
            r"производительност|труба\s+наполняет",
            re.IGNORECASE,
        ),
    ),
    (
        "heur_calculus_in_non_calc",
        lambda t: t != "Математический анализ и функции",
        re.compile(
            r"производн|первообразн|интеграл|\bпредел(?:а|у|ом|е|ы|ов)?\b|"
            r"касательн\w*\s+к\s+график",
            re.IGNORECASE,
        ),
    ),
]


def is_technical_subtopic(subtopic: str | None) -> bool:
    if not subtopic or not isinstance(subtopic, str):
        return True
    s = subtopic.strip()
    if len(s) < 3:
        return True
    low = s.lower()
    return any(tok in low for tok in TECH_SUBTOPIC_TOKENS)


def norm_text(val: str | None) -> str:
    return (val or "").strip()


def load_modified_ids() -> dict[str, set[str]]:
    """Return mapping pid -> set of reasons why it was modified/restored after classification."""
    reasons = defaultdict(set)

    # 1. Compare against initial batches (what primary classification actually saw)
    batches_map = {}
    for fn in sorted(glob.glob(str(BATCHES_DIR / "*.json"))):
        with open(fn, "r", encoding="utf-8") as f:
            for item in json.load(f):
                batches_map[item["id"]] = item

    # 2. Compare against merged_problems.json (pre-07_fix_data and pre-QA-fixes)
    merged_map = {}
    if MERGED_PATH.exists():
        with open(MERGED_PATH, "r", encoding="utf-8") as f:
            for item in json.load(f):
                merged_map[item["id"]] = item

    # 3. Load qa_issues.json (primary entries)
    if QA_ISSUES_PATH.exists():
        with open(QA_ISSUES_PATH, "r", encoding="utf-8") as f:
            for item in json.load(f):
                if not item.get("is_clone") and item.get("id"):
                    reasons[item["id"]].add("qa_issues_primary")

    # 4. Load qa_fixes and qa_recheck_fixes (primary entries)
    for d in (QA_FIXES_DIR, QA_RECHECK_FIXES_DIR):
        for fn in sorted(glob.glob(str(d / "*.json"))):
            with open(fn, "r", encoding="utf-8") as f:
                for item in json.load(f):
                    qid = item.get("qa_id") or ""
                    if qid and "__clone_" not in qid:
                        reasons[qid].add(f"fixed_in_{d.name}")

    return reasons, batches_map, merged_map


def main():
    with open(DB_PATH, "r", encoding="utf-8") as f:
        db = json.load(f)

    mod_reasons_map, batches_map, merged_map = load_modified_ids()

    # Build clean valid_taxonomy.json
    taxonomy_counts = defaultdict(Counter)
    for p in db:
        topic = (p.get("topic") or "").strip()
        subtopic = (p.get("subtopic") or "").strip()
        if not topic or is_technical_subtopic(subtopic):
            continue
        # Skip single-entry duplicate subtopic in Algebra that clearly belongs in Trigonometry
        if topic == "Алгебра, уравнения и системы" and subtopic == "Логарифмические и обратные тригонометрические уравнения":
            continue
        taxonomy_counts[topic][subtopic] += 1

    valid_taxonomy = {
        topic: sorted(subs.keys())
        for topic, subs in sorted(taxonomy_counts.items())
    }
    with open(TAXONOMY_OUT, "w", encoding="utf-8") as f:
        json.dump(valid_taxonomy, f, ensure_ascii=False, indent=2)

    suspects = []
    rule_counts = Counter()

    for p in db:
        pid = p["id"]
        topic = p.get("topic") or ""
        subtopic = p.get("subtopic") or ""
        stmt = p.get("statement") or ""
        diff = p.get("difficulty")
        pnum = p.get("problem_number")
        pts = p.get("points")
        stage = p.get("stage")

        reasons = []

        # Rule 1: Technical subtopic (or missing topic)
        if not topic.strip() or is_technical_subtopic(subtopic):
            reasons.append("rule1_technical_subtopic")

        # Rule 2: Previously broken / restored / updated
        r2 = set(mod_reasons_map.get(pid, set()))
        if pid in batches_map:
            b = batches_map[pid]
            if norm_text(stmt) != norm_text(b.get("statement")):
                r2.add("statement_changed_vs_batches")
            if norm_text(p.get("solution")) != norm_text(b.get("solution")):
                r2.add("solution_changed_vs_batches")
        if pid in merged_map:
            m = merged_map[pid]
            if norm_text(stmt) != norm_text(m.get("statement")):
                r2.add("statement_changed_vs_merged")
            if norm_text(p.get("solution")) != norm_text(m.get("solution")):
                r2.add("solution_changed_vs_merged")
            if norm_text(p.get("answer")) != norm_text(m.get("answer")):
                r2.add("answer_changed_vs_merged")
        if r2:
            reasons.append("rule2_restored_or_updated:" + ",".join(sorted(r2)))

        # Rule 3: Topic mismatch heuristics on statement only
        for rname, topic_pred, pattern in TOPIC_HEURISTICS:
            if topic_pred(topic) and pattern.search(stmt):
                reasons.append(f"rule3_{rname}")

        # Rule 4: Difficulty anomalies
        if not isinstance(diff, int) or diff < 1 or diff > 10:
            reasons.append("rule4_invalid_difficulty")
        else:
            is_final = (stage is None) or ("_fin_" in pid.lower()) or ("закл" in str(stage).lower())
            try:
                pnum_int = int(pnum)
            except (TypeError, ValueError):
                pnum_int = None

            if pnum_int is not None:
                if pnum_int <= 1 and diff >= 8:
                    reasons.append("rule4_early_problem_high_diff")
                elif pnum_int >= 6 and is_final and diff <= 4:
                    reasons.append("rule4_late_final_low_diff")
                elif pnum_int >= 6 and diff <= 3:
                    reasons.append("rule4_late_problem_very_low_diff")

            if pts is not None and isinstance(pts, (int, float)):
                if pts >= 6 and diff <= 3:
                    reasons.append("rule4_high_points_low_diff")
                elif pts <= 3 and diff >= 7:
                    reasons.append("rule4_low_points_high_diff")

        if reasons:
            # Count top-level rule categories + detailed reasons (unique per problem)
            top_rules = {r.split(":")[0] for r in reasons}
            if any(tr.startswith("rule3_") for tr in top_rules):
                rule_counts["rule3_topic_heuristic_any"] += 1
            if any(tr.startswith("rule4_") for tr in top_rules):
                rule_counts["rule4_difficulty_anomaly_any"] += 1
            for tr in top_rules:
                rule_counts[tr] += 1

            suspects.append({
                "id": pid,
                "year": p.get("year"),
                "stage": stage,
                "grade": p.get("grade"),
                "problem_number": pnum,
                "points": pts,
                "statement": stmt,
                "solution": p.get("solution") or "",
                "answer": p.get("answer") or "",
                "topic": topic,
                "subtopic": subtopic,
                "difficulty": diff,
                "suspect_reasons": reasons,
            })

    with open(SUSPECTS_OUT, "w", encoding="utf-8") as f:
        json.dump(suspects, f, ensure_ascii=False, indent=2)

    print(f"Total primary problems: {len(db)}")
    print(f"Total unique suspects: {len(suspects)} -> saved to {SUSPECTS_OUT}")
    print("Breakdown by rule:")
    for k, v in sorted(rule_counts.items()):
        print(f"  {k}: {v}")
    print(f"\nSaved valid taxonomy ({len(valid_taxonomy)} topics, {sum(len(v) for v in valid_taxonomy.values())} subtopics) -> {TAXONOMY_OUT}")


if __name__ == "__main__":
    main()
