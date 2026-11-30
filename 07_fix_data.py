import json
import re
from pathlib import Path


FIG_MENTION_RE = re.compile(
    r"на\s+рисунк|см\.\s*рис|на\s+чертеж|на\s+чертёж|привед[её]н\s+график|на\s+график|изображ[её]н\s+на\s+рис",
    re.IGNORECASE,
)


def norm_variant(v: str | None) -> str:
    if not v:
        return ""
    s = str(v).strip().lower()
    s = s.replace("№", "").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s)
    return s


def norm_pnum(n) -> str:
    if n is None:
        return ""
    return str(n).strip()


def split_images(entry: dict) -> tuple[int, int]:
    imgs = entry.get("images") or []
    stmt = entry.get("statement") or ""
    has_fig_mention = bool(FIG_MENTION_RE.search(stmt))

    stmt_imgs = list(entry.get("statement_images") or [])
    sol_imgs = list(entry.get("solution_images") or [])

    for img in imgs:
        low = img.lower()
        is_from_solutions = ("resheniya" in low) or ("solutions" in low)
        if is_from_solutions or not has_fig_mention:
            if img not in sol_imgs:
                sol_imgs.append(img)
        else:
            if img not in stmt_imgs:
                stmt_imgs.append(img)

    entry["statement_images"] = stmt_imgs
    entry["solution_images"] = sol_imgs
    entry.pop("images", None)
    return len(stmt_imgs), len(sol_imgs)


def main():
    db_path = Path("work/final_database.json")
    with open(db_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    initial_empty_primary = sum(1 for p in data if len((p.get("statement") or "").strip()) < 15)
    initial_empty_clones = sum(
        1 for p in data for c in (p.get("clones") or []) if len((c.get("statement") or "").strip()) < 15
    )
    print(f"Initial: {len(data)} primary ({initial_empty_primary} empty/short), {initial_empty_clones} empty/short clones")

    # --- Stage 1: Restore 1992 statements from work/extracted/1991-1992_chunk_12..14.json ---
    ext_1992 = []
    for fn in ("1991-1992_chunk_12.json", "1991-1992_chunk_13.json", "1991-1992_chunk_14.json"):
        p = Path("work/extracted") / fn
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                ext_1992.extend(json.load(f))

    ext_map = {}
    for item in ext_1992:
        stmt = (item.get("statement") or "").strip()
        if len(stmt) >= 15:
            key = (norm_variant(item.get("variant")), norm_pnum(item.get("problem_number")))
            ext_map.setdefault(key, item)

    restored_1992 = 0
    restored_stmts_prefixes = set()
    for p in data:
        if p.get("year") == 1992 and len((p.get("statement") or "").strip()) < 15:
            key = (norm_variant(p.get("variant")), norm_pnum(p.get("problem_number")))
            match = ext_map.get(key)
            if match:
                p["statement"] = match["statement"].strip()
                if p.get("subtopic") == "Пустое условие (нет текста)":
                    p["subtopic"] = "Восстановлено из 1992"
                restored_1992 += 1
                restored_stmts_prefixes.add(p["statement"][:60])

    print(f"Stage 1a: Restored {restored_1992} empty 1992 statements from extracted chunks 12-14.")

    # Remove mislabeled 1991 duplicates that actually belong to 1992 chunk_13/14
    removed_1991_dups = 0
    cleaned_data = []
    for p in data:
        if p.get("year") == 1991:
            stmt_prefix = (p.get("statement") or "").strip()[:60]
            has_own_ans = bool((p.get("answer") or "").strip() or (p.get("solution") or "").strip())
            if stmt_prefix in restored_stmts_prefixes and not has_own_ans:
                removed_1991_dups += 1
                continue
        cleaned_data.append(p)
    data = cleaned_data
    print(f"Stage 1b: Removed {removed_1991_dups} mislabeled 1991 duplicate entries (already restored to 1992).")

    # --- Stage 2: Check if statement is glued into solution ---
    extracted_from_sol = 0
    sol_split_re = re.compile(r"^(.*?)\n+(?:Решение|Доказательство)[.:]\s*(.+)$", re.DOTALL)
    for p in data:
        if len((p.get("statement") or "").strip()) < 15 and (p.get("solution") or "").strip():
            m = sol_split_re.match(p["solution"].strip())
            if m and len(m.group(1).strip()) >= 15:
                p["statement"] = m.group(1).strip()
                p["solution"] = m.group(2).strip()
                extracted_from_sol += 1
    print(f"Stage 2: Extracted {extracted_from_sol} statements from solution text.")

    # --- Stage 3: Move remaining empty/short statements to work/orphans_no_statement.json ---
    orphans = []
    final_data = []
    removed_clones = 0

    for p in data:
        if len((p.get("statement") or "").strip()) < 15:
            orphans.append({"type": "primary", "record": p})
            continue

        new_clones = []
        for idx, c in enumerate(p.get("clones") or []):
            if len((c.get("statement") or "").strip()) < 15:
                orphans.append({"type": "clone", "parent_id": p["id"], "clone_index": idx, "record": c})
                removed_clones += 1
            else:
                new_clones.append(c)
        p["clones"] = new_clones
        final_data.append(p)

    print(f"Stage 3: Moved {len(orphans)} unrecoverable entries to orphans_no_statement.json "
          f"({len(orphans) - removed_clones} primary, {removed_clones} clones).")

    # --- Stage 4: Split images into statement_images & solution_images ---
    total_stmt_imgs = 0
    total_sol_imgs = 0
    for p in final_data:
        si, soi = split_images(p)
        total_stmt_imgs += si
        total_sol_imgs += soi
        for c in p.get("clones") or []:
            csi, csoi = split_images(c)
            total_stmt_imgs += csi
            total_sol_imgs += csoi

    print(f"Stage 4: Split images -> statement_images: {total_stmt_imgs}, solution_images: {total_sol_imgs}")

    # Write outputs
    orphans_path = Path("work/orphans_no_statement.json")
    with open(orphans_path, "w", encoding="utf-8") as f:
        json.dump(orphans, f, ensure_ascii=False, indent=2)

    with open(db_path, "w", encoding="utf-8") as f:
        json.dump(final_data, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(final_data)} clean primary problems to {db_path}")


if __name__ == "__main__":
    main()
