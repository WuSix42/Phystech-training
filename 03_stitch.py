import glob
import json
import os
import re
from collections import defaultdict
from difflib import SequenceMatcher

EXTRACTED_DIR = os.path.join("work", "extracted")
STITCHED_PATH = os.path.join("work", "stitched.json")
BY_YEAR_DIR = os.path.join("work", "by_year")

# Strict physics markers (words & case-sensitive SI/physics units)
PHYS_WORDS_RE = re.compile(
    r"(?:"
    r"\bвольт\w*|\bампер\w*|\bджоул\w*|\bньютон\w*|\bватт\w*|\bпаскал\w*|"
    r"\bгерц\w*|\bтесла\w*|\bвебер\w*|\bгенри\b|\bфарад\w*|\bкулон\w*|\bкельвин\w*|"
    r"\bмоль\w*|\bкалори\w*|\bэнтальпи\w*|\bэнтропи\w*|\bконденсатор\w*|\bрезистор\w*|"
    r"\bкатушк\w*|\bэдс\b|\bиндуктивност\w*|\bсопротивлени\w*|"
    r"\bсилы?\s+тока|\bмагнитн\w*|\bэлектрическ\w*|\bэлектростати\w*|"
    r"\bэлектрон\w*|\bпротон\w*|\bнейтрон\w*|\bфотон\w*|"
    r"\bтермодинами\w*|\bизотерм\w*|\bизобар\w*|\bизохор\w*|\bадиабат\w*|"
    r"\bидеальн\w*\s+газ\w*|\bпоршень\b|\bпоршн\w*|"
    r"\bлинз[аыуе]\b|\bфокусн\w*\s+расстояни\w*|\bпреломлени\w*|\bдифракц\w*|\bинтерференц\w*|"
    r"\bускорени[еяю]\s+свободного\s+падени\w*|\bтрени[еяю]\s+скольжени\w*|\bкоэффициент\s+трени\w*|"
    r"\bмаятник\w*|\bимпульс\w*\s+тел\w*|\bкинетическ\w*\s+энерги\w*|\bпотенциальн\w*\s+энерги\w*|"
    r"\bнапряжё?нност\w*\s+(?:электрического|магнитного)\s+поля|\bзакон\s+Ома\b|"
    r"\bамперметр\w*|\bвольтметр\w*|\bреостат\w*|\bдиод\w*|\bтранзистор\w*|"
    r"\bрадиоактив\w*|\bпериод\s+полураспада|"
    r"\bудельн\w+\s+(?:теплоёмк|теплоемк|сопротивлен)"
    r")",
    re.IGNORECASE,
)

PHYS_UNITS_RE = re.compile(
    r"(?<![А-Яа-яA-Za-z])"
    r"(?:кДж|МДж|Дж|кВт|МВт|Вт|кПа|МПа|Па|мкФ|нФ|пФ|мА|мВ|кВ|Гн|Тл|Вб|Кл|Ом|м/с\^?2?|кг/м\^?3)"
    r"(?![А-Яа-яA-Za-z])"
)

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
    if c1 == c2:
        return True
    if c1 in c2 or c2 in c1:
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
    # Fix Latin lookalikes in "Билет P (...)"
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


def check_physics(item: dict):
    txt = " ".join([
        item.get("statement") or "",
        item.get("solution") or "",
        item.get("answer") or "",
    ])
    m1 = PHYS_WORDS_RE.findall(txt)
    m2 = PHYS_UNITS_RE.findall(txt)
    return list(dict.fromkeys(m1 + m2))


def pick_better_text(a: str, b: str) -> str:
    a_s = (a or "").strip()
    b_s = (b or "").strip()
    a_ph = is_placeholder(a_s)
    b_ph = is_placeholder(b_s)
    if a_ph and not b_ph:
        return b_s
    if b_ph and not a_ph:
        return a_s
    if a_ph and b_ph:
        return a_s
    # Only replace a with b if b strictly extends a (e.g. continuation/fuller OCR);
    # never overwrite a valid answer/solution with an unrelated longer one from another section.
    if a_s in b_s:
        return b_s
    if b_s in a_s:
        return a_s
    return a_s


def pick_better_variant(a, b):
    if not a:
        return b
    if not b:
        return a
    sa, sb = str(a).strip(), str(b).strip()
    # Prefer descriptive name like "Вариант 1" or "Билет 1" over bare "1"
    if sa.isdigit() and not sb.isdigit():
        return sb
    if sb.isdigit() and not sa.isdigit():
        return sa
    return sa if len(sa) >= len(sb) else sb


def merge_list_unique(a, b):
    res = []
    seen = set()
    for x in (a or []) + (b or []):
        key = json.dumps(x, sort_keys=True, ensure_ascii=False) if isinstance(x, (dict, list)) else str(x)
        if key not in seen:
            seen.add(key)
            res.append(x)
    return res


def merge_records(dst: dict, src: dict) -> dict:
    dst["statement"] = pick_better_text(dst.get("statement", ""), src.get("statement", ""))
    dst["solution"] = pick_better_text(dst.get("solution", ""), src.get("solution", ""))
    dst["answer"] = pick_better_text(dst.get("answer", ""), src.get("answer", ""))
    dst["variant"] = pick_better_variant(dst.get("variant"), src.get("variant"))
    if dst.get("grade") is None and src.get("grade") is not None:
        dst["grade"] = src["grade"]
    if dst.get("stage") is None and src.get("stage") is not None:
        dst["stage"] = src["stage"]
    if dst.get("points") is None and src.get("points") is not None:
        dst["points"] = src["points"]
    dst["images"] = merge_list_unique(dst.get("images"), src.get("images"))
    if "diagrams_to_crop" in dst or "diagrams_to_crop" in src:
        dst["diagrams_to_crop"] = merge_list_unique(dst.get("diagrams_to_crop"), src.get("diagrams_to_crop"))
    return dst


def main():
    files = sorted(glob.glob(os.path.join(EXTRACTED_DIR, "*.json")))
    print(f"Found {len(files)} extracted JSON files.")

    # Group files by series to propagate variant/grade across chunk boundaries
    series_files = defaultdict(list)
    for f in files:
        series, chunk_idx = get_series_and_chunk(f)
        series_files[series].append((chunk_idx, f))
    for series in series_files:
        series_files[series].sort()

    raw_records = []
    physics_removed = []
    dropped_empty = 0

    for series, chunk_list in sorted(series_files.items()):
        last_variant = None
        last_grade = None
        last_stage = None

        for _, f in chunk_list:
            with open(f, "r", encoding="utf-8") as fp:
                items = json.load(fp)
            if not isinstance(items, list):
                items = [items]

            for it in items:
                yr = fix_year(it.get("year"), f)
                stmt = (it.get("statement") or "").strip()
                sol = (it.get("solution") or "").strip()
                ans = (it.get("answer") or "").strip()

                # Drop completely empty or pure continuation junk with no problem_number
                pnum_norm = normalize_pnum(it.get("problem_number"))
                if not stmt and not sol and not ans:
                    dropped_empty += 1
                    continue
                if pnum_norm is None and (is_placeholder(stmt) or not stmt) and (is_placeholder(sol) or not sol):
                    dropped_empty += 1
                    continue

                # Physics filter
                phys_hits = check_physics(it)
                if phys_hits:
                    physics_removed.append({
                        "file": os.path.basename(f),
                        "year": yr,
                        "variant": it.get("variant"),
                        "problem_number": it.get("problem_number"),
                        "markers": phys_hits,
                        "snippet": stmt[:120],
                    })
                    continue

                var = it.get("variant")
                grade = it.get("grade")
                stage = it.get("stage")

                # Propagate variant/grade/stage across chunk boundary when missing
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

                rec = {
                    "year": yr,
                    "stage": normalize_stage(stage),
                    "grade": grade,
                    "variant": var,
                    "problem_number": int(pnum_norm) if pnum_norm and pnum_norm.isdigit() else pnum_norm,
                    "points": it.get("points"),
                    "statement": stmt,
                    "solution": sol,
                    "answer": ans,
                    "images": it.get("images") or [],
                    "_series": series,
                }
                if it.get("diagrams_to_crop"):
                    rec["diagrams_to_crop"] = it["diagrams_to_crop"]
                raw_records.append(rec)

    print(f"Loaded {len(raw_records)} records (dropped {dropped_empty} empty/continuation fragments).")
    print(f"Physics filter removed {len(physics_removed)} records:")
    for pr in physics_removed:
        print(f"  - [{pr['file']}] {pr['year']} | {pr['variant']} | #{pr['problem_number']} | markers={pr['markers']} | {pr['snippet']}")

    # Determine single-grade years so grade=None can align with grade=11 (e.g., 2026)
    grades_by_year = defaultdict(set)
    for r in raw_records:
        if r["grade"] is not None:
            grades_by_year[r["year"]].add(r["grade"])

    for r in raw_records:
        if r["grade"] is None and len(grades_by_year[r["year"]]) == 1:
            r["grade"] = next(iter(grades_by_year[r["year"]]))

    # Deduplicate & stitch by (year, stage, grade, norm_variant, norm_pnum)
    buckets = defaultdict(list)  # key -> list of merged records (usually 1, >1 if distinct problems share key)

    for r in raw_records:
        norm_var = normalize_variant(r["variant"])
        norm_pnum = str(r["problem_number"]) if r["problem_number"] is not None else None
        key = (r["year"], r["stage"], r["grade"], norm_var, norm_pnum)

        # Fallback: if grade is None (e.g. multi-grade year 2024), try matching existing bucket with same (year, stage, *, norm_var, norm_pnum)
        if r["grade"] is None and key not in buckets:
            for existing_key in list(buckets.keys()):
                if (existing_key[0], existing_key[1], existing_key[3], existing_key[4]) == (r["year"], r["stage"], norm_var, norm_pnum):
                    key = existing_key
                    break

        candidates = buckets[key]
        matched = False
        for idx, existing in enumerate(candidates):
            s_ex = existing["statement"]
            s_new = r["statement"]
            if not is_placeholder(s_ex) and not is_placeholder(s_new) and statements_similar(s_ex, s_new):
                candidates[idx] = merge_records(existing, r)
                matched = True
                break
            # Answer/solution-only fragment: only stitch if unambiguous (single candidate,
            # compatible series, and does not conflict with an already-attached distinct answer)
            if (is_placeholder(s_ex) or is_placeholder(s_new)) and len(candidates) == 1:
                same_series = existing.get("_series") == r.get("_series")
                resh_pair = (
                    (existing.get("_series") or "").startswith(str(r["year"]))
                    and (r.get("_series") or "").startswith(str(r["year"]))
                    and ("resheniya" in (existing.get("_series") or "") or "resheniya" in (r.get("_series") or ""))
                )
                if same_series or resh_pair:
                    ex_ans = (existing.get("answer") or "").strip()
                    new_ans = (r.get("answer") or "").strip()
                    if ex_ans and new_ans and ex_ans != new_ans and ex_ans not in new_ans and new_ans not in ex_ans:
                        continue
                    candidates[idx] = merge_records(existing, r)
                    matched = True
                    break
        if not matched:
            candidates.append(r)

    # Flatten buckets
    stitched = []
    for key in sorted(buckets.keys(), key=lambda k: (str(k[0]), str(k[1] or ""), str(k[2] or ""), str(k[3] or ""), str(k[4] or ""))):
        for rec in buckets[key]:
            rec.pop("_series", None)
            # Clean placeholder-only fields
            if is_placeholder(rec["statement"]):
                rec["statement"] = ""
            if is_placeholder(rec["solution"]):
                rec["solution"] = ""
            stitched.append(rec)

    # Second pass: deduplicate any remaining exact/near-identical statements within same (year, problem_number)
    # where one had variant=None
    by_year_pnum = defaultdict(list)
    final_stitched = []
    extra_dups = 0
    for rec in stitched:
        if rec["variant"] is None and rec["statement"]:
            # Try to find a matching statement in same year
            found = False
            for prev in by_year_pnum[(rec["year"], rec["problem_number"])]:
                if statements_similar(prev["statement"], rec["statement"]):
                    merge_records(prev, rec)
                    found = True
                    extra_dups += 1
                    break
            if found:
                continue
        by_year_pnum[(rec["year"], rec["problem_number"])].append(rec)
        final_stitched.append(rec)

    # Stats
    total = len(final_stitched)
    with_solution = sum(1 for r in final_stitched if r["solution"].strip())
    answer_only = sum(1 for r in final_stitched if not r["solution"].strip() and r["answer"].strip())
    no_solution = sum(1 for r in final_stitched if not r["solution"].strip() and not r["answer"].strip())

    print("\n=== Stitching Statistics ===")
    print(f"Total unique problems: {total} (extra variant=None dups merged: {extra_dups})")
    print(f"With full solution:    {with_solution}")
    print(f"Answer only:           {answer_only}")
    print(f"Without solution/ans:  {no_solution}")

    with open(STITCHED_PATH, "w", encoding="utf-8") as fp:
        json.dump(final_stitched, fp, ensure_ascii=False, indent=2)
    print(f"\nSaved {STITCHED_PATH}")

    os.makedirs(BY_YEAR_DIR, exist_ok=True)
    by_year = defaultdict(list)
    for r in final_stitched:
        by_year[r["year"]].append(r)

    for yr, items in sorted(by_year.items(), key=lambda x: str(x[0])):
        out_path = os.path.join(BY_YEAR_DIR, f"{yr}.json")
        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(items, fp, ensure_ascii=False, indent=2)

    print(f"Split into {len(by_year)} files in {BY_YEAR_DIR}/")


if __name__ == "__main__":
    main()
