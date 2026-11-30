import json
import os
import re
from pathlib import Path


def check_latex(text: str) -> list[str]:
    if not text:
        return []
    issues = []

    # 1. Check replacement / unreadable characters
    if "\ufffd" in text:
        issues.append("Contains replacement character \\ufffd")
    # Control chars other than \n, \r, \t
    ctrl = [ch for ch in text if ord(ch) < 32 and ch not in ("\n", "\r", "\t")]
    if ctrl:
        issues.append(f"Contains control characters: {[hex(ord(c)) for c in set(ctrl)]}")

    # 2. Check $$ and $ parity (ignoring escaped \$)
    # Replace escaped \$ with placeholder
    cleaned = text.replace(r"\$", "ESCAPED_DOLLAR")
    # Count $$
    double_dollars = len(re.findall(r"\$\$", cleaned))
    if double_dollars % 2 != 0:
        issues.append(f"Odd number of '$$' ({double_dollars})")
    # Remove $$ and check single $
    without_double = re.sub(r"\$\$", "", cleaned)
    single_dollars = without_double.count("$")
    if single_dollars % 2 != 0:
        issues.append(f"Odd number of '$' ({single_dollars})")

    # 3. Check \begin{...} and \end{...}
    begins = re.findall(r"\\begin\{([^}]+)\}", text)
    ends = re.findall(r"\\end\{([^}]+)\}", text)
    if len(begins) != len(ends):
        issues.append(f"Mismatched \\begin/\\end count: begins={begins}, ends={ends}")
    else:
        # Check stack order
        stack = []
        tokens = re.findall(r"\\(begin|end)\{([^}]+)\}", text)
        for kind, env in tokens:
            if kind == "begin":
                stack.append(env)
            else:
                if not stack or stack[-1] != env:
                    issues.append(f"Mismatched environment: expected {stack[-1] if stack else 'None'}, got \\end{{{env}}}")
                    break
                stack.pop()

    # 4. Check curly braces balance (ignoring \{ and \})
    brace_text = text.replace(r"\{", "").replace(r"\}", "")
    depth = 0
    for ch in brace_text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                issues.append("Unmatched closing '}'")
                break
    if depth > 0:
        issues.append(f"Unclosed '{{' (depth={depth})")

    return issues


def audit_database(db_path: str = "work/final_database.json") -> dict:
    with open(db_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    latex_problems = []
    missing_images = []
    empty_statements = []

    def inspect_entry(entry: dict, prefix: str, parent_id: str):
        pid = entry.get("id", parent_id)
        year = entry.get("year")
        variant = entry.get("variant")
        pnum = entry.get("problem_number")

        stmt = entry.get("statement") or ""
        if len(stmt.strip()) < 15:
            empty_statements.append({"id": pid, "loc": prefix, "year": year, "variant": variant, "pnum": pnum})

        for field in ("statement", "solution", "answer"):
            val = entry.get(field) or ""
            errs = check_latex(val)
            if errs:
                latex_problems.append({
                    "id": pid,
                    "loc": prefix,
                    "field": field,
                    "year": year,
                    "variant": variant,
                    "pnum": pnum,
                    "issues": errs,
                    "snippet": val[:250].replace("\n", "\\n"),
                })

        for img_field in ("images", "statement_images", "solution_images"):
            for img in entry.get(img_field) or []:
                if not Path(img).exists():
                    missing_images.append({
                        "id": pid,
                        "loc": prefix,
                        "year": year,
                        "image": img,
                    })

    for idx, prob in enumerate(data):
        pid = prob.get("id", f"idx_{idx}")
        inspect_entry(prob, "primary", pid)
        for c_idx, clone in enumerate(prob.get("clones") or []):
            inspect_entry(clone, f"clone[{c_idx}]", pid)

    report = {
        "total_primary": len(data),
        "total_clones": sum(len(p.get("clones") or []) for p in data),
        "latex_issues_count": len(latex_problems),
        "missing_images_count": len(missing_images),
        "empty_statements_count": len(empty_statements),
        "latex_problems": latex_problems,
        "missing_images": missing_images,
        "empty_statements": empty_statements,
    }
    return report


if __name__ == "__main__":
    rep = audit_database()
    print(f"Total primary: {rep['total_primary']}, Total clones: {rep['total_clones']}")
    print(f"LaTeX issues: {rep['latex_issues_count']}")
    print(f"Missing images: {rep['missing_images_count']}")
    print(f"Empty statements: {rep['empty_statements_count']}")

    if rep["latex_problems"]:
        print("\n--- LaTeX Problems ---")
        for item in rep["latex_problems"]:
            print(f"[{item['id']} | {item['loc']} | {item['field']}] year={item['year']} {item['variant']} #{item['pnum']}")
            print(f"  Issues: {item['issues']}")
            print(f"  Snippet: {item['snippet']}")

    if rep["missing_images"]:
        print("\n--- Missing Images ---")
        for item in rep["missing_images"]:
            print(f"[{item['id']} | {item['loc']}] year={item['year']} missing={item['image']}")

    if rep["empty_statements"]:
        print("\n--- Empty Statements ---")
        for item in rep["empty_statements"]:
            print(item)
