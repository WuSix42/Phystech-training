import glob
import json
import os
import re
from collections import defaultdict
from difflib import SequenceMatcher

EXTRACTED_DIR = os.path.join("work", "extracted")
STITCHED_PATH = os.path.join("work", "stitched.json")
FINAL_DB_PATH = os.path.join("work", "final_database.json")
MANIFEST_PATH = os.path.join("work", "manifest.json")

PLACEHOLDER_PREFIXES = ("[начало на пред. стр.]", "[продолжение")


def is_placeholder(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return True
    return any(t.startswith(p) for p in PLACEHOLDER_PREFIXES)


def clean_text_for_sim(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\\[a-z]+", "", t)
    return t.strip()


def statements_similar(s1: str, s2: str) -> bool:
    c1 = clean_text_for_sim(s1)
    c2 = clean_text_for_sim(s2)
    if not c1 or not c2:
        return True
    if c1 == c2 or c1 in c2 or c2 in c1:
        return True
    return SequenceMatcher(None, c1[:400], c2[:400]).ratio() >= 0.65


def normalize_stage(stage):
    if stage is None:
        return None
    s = str(stage).strip().lower()
    if not s:
        return None
    if s in ("выезд", "выездной"):
        return "выезд"
    return s


def normalize_variant(variant):
    if variant is None:
        return None
    v = str(variant).strip()
    if not v:
        return None
    v_fixed = re.sub(r"(?i)(билет|вариант)\s+P\b", r"\1 Р", v)
    m = re.match(r"^(?:билет|вариант)\s*(?:№\s*)?(\d+)$", v_fixed, re.IGNORECASE)
    if m:
        return f"v{int(m.group(1))}"
    m2 = re.match(r"^(\d+)$", v_fixed)
    if m2:
        return f"v{int(m2.group(1))}"
    return re.sub(r"\s+", " ", v_fixed).lower()


def normalize_pnum(pnum):
    if pnum is None:
        return None
    s = str(pnum).strip()
    if not s or s.lower() == "continuation":
        return None
    return s


def get_series_and_chunk(filename: str):
    base = os.path.basename(filename)
    m = re.match(r"^(.+?)_t?chunk_(\d+)\.json$", base)
    if m:
        return m.group(1), int(m.group(2))
    return base, 0


def fix_year(raw_year, filename: str):
    base = os.path.basename(filename)
    if base == "1986-1988_chunk_15.json":
        return 1987
    if base == "1986-1988_chunk_23.json":
        return 1988
    if base == "1986-1988_chunk_31.json":
        return 1986
    if isinstance(raw_year, int):
        return raw_year
    if isinstance(raw_year, str) and raw_year.strip().isdigit():
        return int(raw_year.strip())
    m = re.match(r"^(\d{4})\b", base)
    if m:
        return int(m.group(1))
    return raw_year


def flatten_final_db(db):
    records = []
    for p in db:
        records.append(("primary", p))
        for c in p.get("clones") or []:
            records.append(("clone", c))
    return records


def main():
    print("=" * 70)
    print("1. DIAGNOSING 1989, Билет №8, № 3")
    print("=" * 70)

    if os.path.exists(MANIFEST_PATH):
        with open(MANIFEST_PATH, "r", encoding="utf-8") as fp:
            manifest = json.load(fp)
        print("Manifest docs mentioning 1989:")
        if isinstance(manifest, list):
            for m in manifest:
                if "1989" in json.dumps(m, ensure_ascii=False):
                    print(" ", m)
        elif isinstance(manifest, dict):
            for k, v in manifest.items():
                if "1989" in json.dumps({k: v}, ensure_ascii=False):
                    print(" ", k, v)

    files = sorted(glob.glob(os.path.join(EXTRACTED_DIR, "*.json")))
    series_files = defaultdict(list)
    for f in files:
        series, chunk_idx = get_series_and_chunk(f)
        series_files[series].append((chunk_idx, f))
    for series in series_files:
        series_files[series].sort()

    all_extracted = []
    for series, chunk_list in sorted(series_files.items()):
        last_variant = None
        last_grade = None
        last_stage = None
        for chunk_idx, f in chunk_list:
            with open(f, "r", encoding="utf-8") as fp:
                items = json.load(fp)
            if not isinstance(items, list):
                items = [items]
            for it_idx, it in enumerate(items):
                yr = fix_year(it.get("year"), f)
                var = it.get("variant")
                grade = it.get("grade")
                stage = it.get("stage")
                if var is None and last_variant is not None:
                    var = last_variant
                    if grade is None:
                        grade = last_grade
                    if stage is None:
                        stage = last_stage
                else:
                    if var is not None:
                        last_variant = var
                        last_grade = grade
                        last_stage = stage
                pnum_norm = normalize_pnum(it.get("problem_number"))
                rec = {
                    "file": os.path.basename(f),
                    "series": series,
                    "chunk_idx": chunk_idx,
                    "item_idx": it_idx,
                    "year": yr,
                    "raw_year": it.get("year"),
                    "stage": normalize_stage(stage),
                    "grade": grade,
                    "variant": var,
                    "norm_variant": normalize_variant(var),
                    "problem_number": int(pnum_norm) if pnum_norm and pnum_norm.isdigit() else pnum_norm,
                    "statement": (it.get("statement") or "").strip(),
                    "solution": (it.get("solution") or "").strip(),
                    "answer": (it.get("answer") or "").strip(),
                }
                all_extracted.append(rec)

                if yr == 1989 and rec["norm_variant"] == "v8" and str(rec["problem_number"]) == "3":
                    print(f"\n[EXTRACTED] {rec['file']} (series={series}, idx={it_idx})")
                    print(f"  stage={rec['stage']} grade={rec['grade']} variant={rec['variant']} pnum={rec['problem_number']}")
                    print(f"  stmt: {rec['statement'][:160]!r}")
                    print(f"  sol : {rec['solution'][:160]!r}")
                    print(f"  ans : {rec['answer'][:160]!r}")

    with open(STITCHED_PATH, "r", encoding="utf-8") as fp:
        stitched = json.load(fp)
    for r in stitched:
        if r.get("year") == 1989 and normalize_variant(r.get("variant")) == "v8" and str(r.get("problem_number")) == "3":
            print("\n[STITCHED]")
            print(f"  stage={r.get('stage')} grade={r.get('grade')} variant={r.get('variant')} pnum={r.get('problem_number')}")
            print(f"  stmt: {(r.get('statement') or '')[:160]!r}")
            print(f"  sol : {(r.get('solution') or '')[:160]!r}")
            print(f"  ans : {(r.get('answer') or '')[:160]!r}")

    with open(FINAL_DB_PATH, "r", encoding="utf-8") as fp:
        final_db = json.load(fp)
    flat_final = flatten_final_db(final_db)
    for kind, r in flat_final:
        if r.get("year") == 1989 and normalize_variant(r.get("variant")) == "v8" and str(r.get("problem_number")) == "3":
            print(f"\n[FINAL_DB {kind}] id={r.get('id')}")
            print(f"  stage={r.get('stage')} grade={r.get('grade')} variant={r.get('variant')} pnum={r.get('problem_number')}")
            print(f"  stmt: {(r.get('statement') or '')[:160]!r}")
            print(f"  sol : {(r.get('solution') or '')[:160]!r}")
            print(f"  ans : {(r.get('answer') or '')[:160]!r}")

    print("\n" + "=" * 70)
    print("2. COLLISIONS IN work/extracted/")
    print("=" * 70)
    by_key = defaultdict(list)
    for r in all_extracted:
        if not r["statement"] and not r["solution"] and not r["answer"]:
            continue
        pnum = str(r["problem_number"]) if r["problem_number"] is not None else None
        key = (r["year"], r["stage"], r["grade"], r["norm_variant"], pnum)
        by_key[key].append(r)

    multi_series_collisions = []
    distinct_stmt_collisions = []
    cross_series_answer_stitches = []

    for key, recs in sorted(by_key.items(), key=lambda x: str(x[0])):
        series_set = set(r["series"] for r in recs)
        real_stmts = [r for r in recs if not is_placeholder(r["statement"])]
        ans_only = [r for r in recs if is_placeholder(r["statement"]) and (r["answer"] or r["solution"])]

        # Check if distinct real statements exist under the same key
        clusters = []
        for r in real_stmts:
            placed = False
            for cl in clusters:
                if statements_similar(cl[0]["statement"], r["statement"]):
                    cl.append(r)
                    placed = True
                    break
            if not placed:
                clusters.append([r])

        if len(clusters) > 1:
            distinct_stmt_collisions.append((key, clusters, ans_only))
        if len(series_set) > 1:
            multi_series_collisions.append((key, series_set, recs))
        if ans_only and real_stmts:
            stmt_series = set(r["series"] for r in real_stmts)
            for a in ans_only:
                if a["series"] not in stmt_series:
                    cross_series_answer_stitches.append((key, a, real_stmts))

    print(f"Total keys in extracted: {len(by_key)}")
    print(f"Keys with >1 DISTINCT statement: {len(distinct_stmt_collisions)}")
    for key, clusters, ans_only in distinct_stmt_collisions[:20]:
        print(f"  KEY {key}: {len(clusters)} distinct statements, {len(ans_only)} answer/sol-only fragments")
        for idx, cl in enumerate(clusters):
            print(f"    stmt[{idx}] ({cl[0]['file']}): {cl[0]['statement'][:90]!r}")
        for a in ans_only[:3]:
            print(f"    ans-only ({a['file']}): ans={a['answer'][:60]!r} sol={a['solution'][:60]!r}")

    print(f"\nKeys spanning >1 series: {len(multi_series_collisions)}")
    print(f"Answer/solution-only fragments stitched across DIFFERENT series: {len(cross_series_answer_stitches)}")
    for key, a, real_stmts in cross_series_answer_stitches[:20]:
        print(f"  CROSS-SERIES KEY {key}: ans from {a['file']} ({a['answer'][:50]!r}) -> stmt from {real_stmts[0]['file']} ({real_stmts[0]['statement'][:60]!r})")

    print("\n" + "=" * 70)
    print("3. ANOMALIES IN work/final_database.json (INCLUDING CLONES)")
    print("=" * 70)
    print(f"Total records in final_database (primary + clones): {len(flat_final)}")

    missing_all = []
    dup_answers = defaultdict(list)
    dup_solutions = defaultdict(list)
    heuristic_mismatches = []

    geom_stmt_re = re.compile(r"(треугольник|окружност|трапец|параллелограмм|ромб|пирамид|призм|конус|цилиндр|шар|сфер|площад|радиус|биссектрис|медиан|высот|хорд|касательн|угол\s+[A-ZА-Я])", re.I)
    algebra_sys_re = re.compile(r"(решить\s+систем|решите\s+систем|решить\s+уравнен|решите\s+уравнен|решить\s+неравенств|решите\s+неравенств|найти\s+все\s+значения\s+параметра)", re.I)
    geom_ans_re = re.compile(r"(?:^|\b)(?:S|V|R|r|h|AB|BC|AC|KL|MN|P)\s*=|\\angle|см\b|град", re.I)
    coord_ans_re = re.compile(r"^\s*\([^;]+;[^)]+\)\s*$")

    for kind, r in flat_final:
        stmt = (r.get("statement") or "").strip()
        sol = (r.get("solution") or "").strip()
        ans = (r.get("answer") or "").strip()

        if not sol and not ans:
            missing_all.append((kind, r))

        if ans and len(ans) >= 8:
            dup_answers[ans].append((kind, r))
        if sol and len(sol) >= 40:
            dup_solutions[sol[:200]].append((kind, r))

        # Heuristic mismatches
        if algebra_sys_re.search(stmt) and not geom_stmt_re.search(stmt) and geom_ans_re.search(ans):
            heuristic_mismatches.append(("ALGEBRA_STMT_WITH_GEOM_ANS", kind, r))
        elif geom_stmt_re.search(stmt) and not algebra_sys_re.search(stmt) and coord_ans_re.match(ans) and "координат" not in stmt.lower():
            heuristic_mismatches.append(("GEOM_STMT_WITH_COORD_ANS", kind, r))

    print(f"Missing both solution and answer: {len(missing_all)}")

    dup_ans_diff_stmt = []
    for ans, items in dup_answers.items():
        if len(items) > 1:
            s0 = items[0][1].get("statement") or ""
            if any(not statements_similar(s0, it[1].get("statement") or "") for it in items[1:]):
                dup_ans_diff_stmt.append((ans, items))
    print(f"Identical answers (>=8 chars) attached to DIFFERENT statements: {len(dup_ans_diff_stmt)}")
    for ans, items in dup_ans_diff_stmt[:15]:
        print(f"  ANS={ans[:70]!r} ({len(items)} records):")
        for kind, it in items[:4]:
            print(f"    - [{kind}] {it.get('id')} ({it.get('year')}, {it.get('variant')}, #{it.get('problem_number')}): {(it.get('statement') or '')[:70]!r}")

    dup_sol_diff_stmt = []
    for sol_key, items in dup_solutions.items():
        if len(items) > 1:
            s0 = items[0][1].get("statement") or ""
            if any(not statements_similar(s0, it[1].get("statement") or "") for it in items[1:]):
                dup_sol_diff_stmt.append((sol_key, items))
    print(f"Identical solutions (>=40 chars) attached to DIFFERENT statements: {len(dup_sol_diff_stmt)}")
    for sol_key, items in dup_sol_diff_stmt[:10]:
        print(f"  SOL={sol_key[:70]!r} ({len(items)} records):")
        for kind, it in items[:4]:
            print(f"    - [{kind}] {it.get('id')} ({it.get('year')}, {it.get('variant')}, #{it.get('problem_number')}): {(it.get('statement') or '')[:70]!r}")

    print(f"Heuristic template mismatches: {len(heuristic_mismatches)}")
    for tag, kind, r in heuristic_mismatches[:20]:
        print(f"  [{tag}] {r.get('id')} ({r.get('year')}, {r.get('variant')}, #{r.get('problem_number')}): ans={r.get('answer')!r} | stmt={(r.get('statement') or '')[:70]!r}")


if __name__ == "__main__":
    main()
