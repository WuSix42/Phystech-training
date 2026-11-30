import glob
import json
import os
from collections import defaultdict

ISSUES_PATH = os.path.join("work", "qa_issues.json")
FIX_GROUPS_DIR = os.path.join("work", "qa_fix_groups")
FIXES_DIR = os.path.join("work", "qa_fixes")


def year_to_doc_id(year):
    if year in (1986, 1987, 1988):
        return "1986-1988"
    if year in (1989, 1990):
        return "1989-1990"
    if year in (1991, 1992):
        return "1991-1992"
    if year in (1994, 1995, 1996):
        return "1994-1996"
    if year in (1998, 1999):
        return "1998-1999"
    return str(year)


def main():
    os.makedirs(FIX_GROUPS_DIR, exist_ok=True)
    os.makedirs(FIXES_DIR, exist_ok=True)

    with open(ISSUES_PATH, "r", encoding="utf-8") as fp:
        issues = json.load(fp)

    groups = defaultdict(list)
    for it in issues:
        doc_id = year_to_doc_id(it["year"])
        groups[doc_id].append(it)

    for doc_id, items in sorted(groups.items()):
        extracted_files = sorted(glob.glob(os.path.join("work", "extracted", f"{doc_id}*.json")))
        pdf_text_files = sorted(glob.glob(os.path.join("work", "pdf_text", f"{doc_id}*")))
        pages_dirs = sorted(glob.glob(os.path.join("work", "pages", f"{doc_id}*")))
        payload = {
            "doc_id": doc_id,
            "extracted_files": extracted_files,
            "pdf_text_files": pdf_text_files,
            "pages_dirs": pages_dirs,
            "issues": items,
        }
        out_path = os.path.join(FIX_GROUPS_DIR, f"{doc_id}.json")
        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(payload, fp, ensure_ascii=False, indent=2)
        print(f"Group {doc_id}: {len(items)} issues | extracted={len(extracted_files)} | pdf_text={len(pdf_text_files)} | pages_dirs={pages_dirs}")


if __name__ == "__main__":
    main()
