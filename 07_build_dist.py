import json
import shutil
from pathlib import Path


def main():
    dist_dir = Path("dist")
    dist_dir.mkdir(exist_ok=True)

    # 1. Copy assets
    src_assets = Path("work/assets")
    dst_assets = dist_dir / "assets"
    if dst_assets.exists():
        shutil.rmtree(dst_assets)
    shutil.copytree(src_assets, dst_assets)
    print(f"Copied assets to {dst_assets}")

    # 2. Load and clean problems database
    with open("work/final_database.json", "r", encoding="utf-8") as f:
        problems = json.load(f)

    def fix_images(imgs):
        if not imgs:
            return []
        res = []
        for p in imgs:
            p_norm = p.replace("\\", "/")
            if p_norm.startswith("work/assets/"):
                p_norm = "assets/" + p_norm[len("work/assets/"):]
            res.append(p_norm)
        return res

    cleaned = []
    for p in problems:
        item = {
            "id": p["id"],
            "year": p.get("year"),
            "stage": p.get("stage"),
            "grade": p.get("grade"),
            "variant": p.get("variant"),
            "problem_number": p.get("problem_number"),
            "points": p.get("points"),
            "topic": p.get("topic") or "Без темы",
            "subtopic": p.get("subtopic") or "Общее",
            "difficulty": p.get("difficulty") or 5,
            "statement": p.get("statement") or "",
            "solution": p.get("solution") or "",
            "answer": p.get("answer") or "",
            "statement_images": fix_images(p.get("statement_images")),
            "solution_images": fix_images(p.get("solution_images")),
            "clones": [],
        }
        for c in p.get("clones") or []:
            item["clones"].append({
                "year": c.get("year"),
                "grade": c.get("grade"),
                "variant": c.get("variant"),
                "problem_number": c.get("problem_number"),
                "points": c.get("points"),
                "statement": c.get("statement") or "",
                "solution": c.get("solution") or "",
                "answer": c.get("answer") or "",
                "statement_images": fix_images(c.get("statement_images")),
                "solution_images": fix_images(c.get("solution_images")),
            })
        cleaned.append(item)

    out_json = dist_dir / "problems.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(cleaned, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Wrote {len(cleaned)} problems to {out_json} ({out_json.stat().st_size / 1024:.1f} KB)")

    # 3. Create SVG icon
    svg_icon = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1d4ed8"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
  </defs>
  <rect width="512" height="512" rx="108" fill="url(#g)"/>
  <text x="256" y="315" text-anchor="middle" font-family="Georgia, serif" font-size="250" font-weight="bold" fill="#ffffff">Φ</text>
</svg>'''
    (dist_dir / "icon.svg").write_text(svg_icon, encoding="utf-8")

    # Try generating PNG icons for PWA compatibility if Pillow is installed
    try:
        from PIL import Image, ImageDraw, ImageFont
        for size in (192, 512):
            img = Image.new("RGBA", (size, size), (29, 78, 216, 255))
            draw = ImageDraw.Draw(img)
            # Draw simple geometric emblem (circle + Phi-like vertical bar)
            pad = size // 6
            stroke = max(8, size // 18)
            draw.ellipse([pad, pad, size - pad, size - pad], outline=(255, 255, 255, 255), width=stroke)
            cx = size // 2
            draw.line([cx, pad // 2, cx, size - pad // 2], fill=(255, 255, 255, 255), width=stroke)
            img.save(dist_dir / f"icon-{size}.png")
        print("Generated icon-192.png and icon-512.png")
    except Exception as e:
        print("Pillow not available for PNG icons, using icon.svg:", e)


if __name__ == "__main__":
    main()
