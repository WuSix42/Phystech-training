"""Crop vision_ocr/djvu diagrams from diagrams_to_crop into work/assets/ and update images."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image

WORK_DIR = Path("work")
EXTRACTED_DIR = WORK_DIR / "extracted"
PAGES_DIR = WORK_DIR / "pages"
ASSETS_DIR = WORK_DIR / "assets"
MANIFEST_PATH = WORK_DIR / "manifest.json"
DEFAULT_PAD_PX = 8


def load_known_doc_ids() -> list[str]:
    """Load doc_ids from manifest.json sorted longest-first for prefix matching."""
    if not MANIFEST_PATH.is_file():
        return []
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    ids: list[str] = []
    for key in ("vision_ocr_jobs", "pdf_text_jobs"):
        for job in data.get(key, []):
            doc_id = job.get("doc_id")
            if doc_id:
                ids.append(doc_id)
    return sorted(set(ids), key=len, reverse=True)


def infer_doc_id(json_path: Path, known_doc_ids: list[str]) -> str | None:
    """Infer doc_id from extracted JSON filename if omitted inside diagrams_to_crop."""
    stem = json_path.stem
    for doc_id in known_doc_ids:
        if stem == doc_id or stem.startswith(f"{doc_id}_"):
            return doc_id
    return None


def crop_diagram(
    page_img_path: Path,
    bbox: list[float],
    out_path: Path,
    pad_px: int = DEFAULT_PAD_PX,
) -> tuple[int, int]:
    """Crop normalized [ymin, xmin, ymax, xmax] (0..1000) from page JPEG into PNG."""
    ymin, xmin, ymax, xmax = [float(v) for v in bbox]
    with Image.open(page_img_path) as im:
        w, h = im.size
        left = max(0, min(w - 1, int(round(xmin / 1000.0 * w)) - pad_px))
        top = max(0, min(h - 1, int(round(ymin / 1000.0 * h)) - pad_px))
        right = max(left + 1, min(w, int(round(xmax / 1000.0 * w)) + pad_px))
        bottom = max(top + 1, min(h, int(round(ymax / 1000.0 * h)) + pad_px))
        cropped = im.crop((left, top, right, bottom))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(out_path, format="PNG", optimize=True)
        return cropped.width, cropped.height


def process_json_file(json_path: Path, known_doc_ids: list[str], pad_px: int) -> dict[str, int]:
    """Crop all diagrams_to_crop in a single extracted JSON file and update images."""
    problems = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(problems, list):
        raise ValueError(f"Expected JSON array in {json_path}")

    fallback_doc_id = infer_doc_id(json_path, known_doc_ids)
    page_counters: dict[tuple[str, int], int] = defaultdict(int)
    cropped_count = 0
    updated_problems = 0

    for idx, prob in enumerate(problems):
        specs = prob.get("diagrams_to_crop") or []
        if not specs:
            continue
        images = list(prob.get("images") or [])
        changed = False

        for spec in specs:
            doc_id = spec.get("doc_id") or fallback_doc_id
            page_num = spec.get("page")
            bbox = spec.get("bbox") or spec.get("box_2d")
            if not doc_id or page_num is None or not bbox or len(bbox) != 4:
                print(f"[WARN] Skipping invalid diagrams_to_crop entry in {json_path.name}#{idx}: {spec}")
                continue

            page_img = PAGES_DIR / doc_id / f"page_{int(page_num):03d}.jpg"
            if not page_img.is_file():
                print(f"[WARN] Missing page image: {page_img}")
                continue

            key = (doc_id, int(page_num))
            page_counters[key] += 1
            crop_idx = page_counters[key]
            out_path = ASSETS_DIR / doc_id / f"page_{int(page_num):03d}_crop_{crop_idx:02d}.png"
            w_px, h_px = crop_diagram(page_img, bbox, out_path, pad_px=pad_px)
            cropped_count += 1
            print(f"[CROP] {out_path.as_posix()} ({w_px}x{h_px} px)")

            posix_path = out_path.as_posix()
            if posix_path not in images:
                images.append(posix_path)
                changed = True

        if changed:
            prob["images"] = images
            updated_problems += 1

    if updated_problems > 0:
        json_path.write_text(json.dumps(problems, ensure_ascii=False, indent=2), encoding="utf-8")

    return {"cropped": cropped_count, "updated_problems": updated_problems}


def main() -> int:
    parser = argparse.ArgumentParser(description="Crop diagrams_to_crop from vision_ocr extracted JSONs.")
    parser.add_argument("files", nargs="*", help="Optional JSON files in work/extracted/ to process.")
    parser.add_argument("--pad", type=int, default=DEFAULT_PAD_PX, help="Padding in pixels around bbox.")
    args = parser.parse_args()

    json_files = [Path(f) for f in args.files] if args.files else sorted(EXTRACTED_DIR.glob("*.json"))
    if not json_files:
        print(f"No JSON files found in {EXTRACTED_DIR}")
        return 0

    known_doc_ids = load_known_doc_ids()
    total_cropped = 0
    total_updated = 0

    for jp in json_files:
        res = process_json_file(jp, known_doc_ids, pad_px=args.pad)
        total_cropped += res["cropped"]
        total_updated += res["updated_problems"]

    print(f"Done. Cropped {total_cropped} diagram(s), updated {total_updated} problem(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
