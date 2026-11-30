"""Ingest Phystech olympiad files from raw_files/ into text and vision_ocr pipelines."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageSequence

Image.MAX_IMAGE_PIXELS = None

RAW_DIR = Path("raw_files")
WORK_DIR = Path("work")
PAGES_DIR = WORK_DIR / "pages"
PDF_TEXT_DIR = WORK_DIR / "pdf_text"
ASSETS_DIR = WORK_DIR / "assets"
CHUNKS_DIR = WORK_DIR / "chunks"
MANIFEST_PATH = WORK_DIR / "manifest.json"

PDF_TEXT_DPI = 150
VISION_OCR_DPI = 170
MAX_PAGE_JPEG_BYTES = 1_000_000
MAX_CHUNK_PDF_BYTES = 3_000_000
CHUNK_PAGES = 4
CHUNK_OVERLAP = 1
MIN_RASTER_PX = 60
MIN_DRAWING_PT = 70.0
DRAWING_PAD_PT = 10.0

CYRILLIC_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def make_doc_id(filename: str, existing_ids: set[str]) -> str:
    """Create a clean, unique filesystem-safe doc_id from a filename."""
    stem = Path(filename).stem.lower()
    out: list[str] = []
    for ch in stem:
        if ch in CYRILLIC_MAP:
            out.append(CYRILLIC_MAP[ch])
        elif ch.isascii() and (ch.isalnum() or ch in "-_"):
            out.append(ch)
        else:
            out.append("_")
    slug = re.sub(r"_+", "_", "".join(out)).strip("_") or "doc"
    if slug in existing_ids:
        ext = Path(filename).suffix.lstrip(".").lower() or "file"
        candidate = f"{slug}_{ext}"
        idx = 2
        while candidate in existing_ids:
            candidate = f"{slug}_{ext}_{idx}"
            idx += 1
        slug = candidate
    existing_ids.add(slug)
    return slug


def parse_filename_metadata(filename: str) -> dict[str, Any]:
    """Extract preliminary year, grade, variants, and doc_type from filename."""
    stem = Path(filename).stem
    lower = stem.lower()

    doc_type = "решения" if "решен" in lower else "условия"

    year_raw: str | None = None
    year_start: int | None = None
    year_end: int | None = None
    year_match = re.match(r"^\s*((?:19|20)\d{2})(?:\s*[-–]\s*((?:19|20)\d{2}))?", stem)
    if year_match:
        y1 = int(year_match.group(1))
        y2 = int(year_match.group(2)) if year_match.group(2) else y1
        year_start, year_end = y1, y2
        year_raw = f"{y1}-{y2}" if y2 != y1 else str(y1)
        rest = stem[year_match.end():]
    else:
        any_year = re.search(r"((?:19|20)\d{2})", stem)
        if any_year:
            y1 = int(any_year.group(1))
            year_start = year_end = y1
            year_raw = str(y1)
        rest = stem

    grade: int | None = None
    grade_match = re.search(r"(\d{1,2})\s*(?:кл\.?|класс\b)", lower)
    if grade_match:
        grade = int(grade_match.group(1))

    variants: str | None = None
    var_match = re.search(r"(\d+\s*[-–]\s*\d+)", rest)
    if var_match:
        variants = re.sub(r"\s+", "", var_match.group(1).replace("–", "-"))

    return {
        "year": year_raw,
        "year_start": year_start,
        "year_end": year_end,
        "grade": grade,
        "variants": variants,
        "doc_type": doc_type,
    }


def find_ddjvu() -> str | None:
    """Locate ddjvu executable on PATH or standard Windows DjVuLibre install paths."""
    found = shutil.which("ddjvu")
    if found:
        return found
    candidates = [
        Path(r"C:\Program Files\DjVuLibre\ddjvu.exe"),
        Path(r"C:\Program Files (x86)\DjVuLibre\ddjvu.exe"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def save_jpeg_under_limit(
    img: Image.Image,
    out_path: Path,
    initial_quality: int = 85,
    max_bytes: int | None = None,
) -> int:
    """Save PIL image as RGB JPEG, optionally enforcing max_bytes."""
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    out_path.parent.mkdir(parents=True, exist_ok=True)

    quality = initial_quality
    while True:
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
        data = buf.getvalue()
        if max_bytes is None or len(data) <= max_bytes or quality <= 40:
            break
        quality -= 10

    scale = 0.85
    cur = rgb
    while max_bytes is not None and len(data) > max_bytes and min(cur.size) > 400:
        new_size = (max(1, int(cur.width * scale)), max(1, int(cur.height * scale)))
        cur = cur.resize(new_size, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        cur.save(buf, format="JPEG", quality=max(quality, 50), optimize=True)
        data = buf.getvalue()

    out_path.write_bytes(data)
    return len(data)


def render_pdf_page_jpeg(
    page: pymupdf.Page,
    out_path: Path,
    dpi: int,
    max_bytes: int | None = None,
) -> int:
    """Render a PyMuPDF page to JPEG at the given DPI."""
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return save_jpeg_under_limit(img, out_path, initial_quality=85, max_bytes=max_bytes)


def _weighted_median(values_weights: list[tuple[float, int]]) -> float:
    """Compute weighted median of (value, weight) pairs."""
    if not values_weights:
        return 0.0
    sorted_vw = sorted(values_weights, key=lambda x: x[0])
    total = sum(w for _, w in sorted_vw)
    acc = 0
    for val, w in sorted_vw:
        acc += w
        if acc >= total / 2.0:
            return val
    return sorted_vw[-1][0]


def extract_structured_page_text(page: pymupdf.Page) -> str:
    """Extract page text via get_text('dict'), tagging likely ^{sup} and _{sub} spans."""
    page_dict = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    blocks = [b for b in page_dict.get("blocks", []) if b.get("type") == 0]

    size_weights: Counter[float] = Counter()
    for blk in blocks:
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                txt = span.get("text", "")
                if txt.strip():
                    size_weights[round(float(span["size"]), 1)] += len(txt.strip())
    body_size = size_weights.most_common(1)[0][0] if size_weights else 11.0

    block_texts: list[str] = []
    for blk in blocks:
        line_texts: list[str] = []
        for line in blk.get("lines", []):
            spans = [
                s for s in line.get("spans", [])
                if s.get("text", "").replace("\x00", "") != ""
            ]
            if not spans:
                continue

            non_ws = [s for s in spans if s["text"].strip()]
            if not non_ws:
                continue

            line_max_size = max(float(s["size"]) for s in non_ws)
            base_candidates = [
                (float(s["origin"][1]), max(1, len(s["text"].strip())))
                for s in non_ws
                if float(s["size"]) >= 0.85 * line_max_size
            ]
            base_y = _weighted_median(base_candidates)
            ref_size = max(line_max_size, min(body_size, line_max_size))

            tokens: list[tuple[str, str, float, float]] = []
            for s in spans:
                raw_txt = s["text"].replace("\x00", "")
                if not raw_txt:
                    continue
                sz = float(s["size"])
                oy = float(s["origin"][1])
                x0, _, x1, _ = s["bbox"]

                role = "normal"
                if raw_txt.strip() and sz <= 0.83 * ref_size:
                    dy = oy - base_y
                    if dy <= -0.10 * ref_size:
                        role = "sup"
                    elif dy >= 0.08 * ref_size:
                        role = "sub"

                if tokens and tokens[-1][0] == role and role != "normal":
                    prev_role, prev_txt, prev_x0, prev_x1 = tokens[-1]
                    gap = x0 - prev_x1
                    sep = " " if gap > 0.22 * sz and not prev_txt.endswith(" ") and not raw_txt.startswith(" ") else ""
                    tokens[-1] = (prev_role, prev_txt + sep + raw_txt, prev_x0, x1)
                else:
                    tokens.append((role, raw_txt, x0, x1))

            parts: list[str] = []
            prev_end_x: float | None = None
            prev_role_out = "normal"
            for role, txt, x0, x1 in tokens:
                if prev_end_x is not None and parts:
                    gap = x0 - prev_end_x
                    prev_str = parts[-1]
                    need_space = (
                        gap > 0.18 * ref_size
                        and not prev_str.endswith((" ", "\t", "(", "[", "{"))
                        and not txt.startswith((" ", "\t", ",", ".", ";", ":", ")", "]", "}"))
                    )
                    if role != "normal" and prev_role_out == "normal" and gap < 0.30 * ref_size:
                        need_space = False
                    if need_space:
                        parts.append(" ")

                if role == "sup":
                    inner = txt.strip()
                    if inner:
                        lead = " " if txt[0].isspace() and parts and not parts[-1].endswith(" ") else ""
                        trail = " " if txt[-1].isspace() else ""
                        parts.append(f"{lead}^{{{inner}}}{trail}")
                elif role == "sub":
                    inner = txt.strip()
                    if inner:
                        lead = " " if txt[0].isspace() and parts and not parts[-1].endswith(" ") else ""
                        trail = " " if txt[-1].isspace() else ""
                        parts.append(f"{lead}_{{{inner}}}{trail}")
                else:
                    parts.append(txt)
                prev_end_x = x1
                prev_role_out = role

            joined = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
            if joined:
                line_texts.append(joined)
        if line_texts:
            block_texts.append("\n".join(line_texts))

    return "\n\n".join(block_texts)


def evaluate_page_text_quality(raw_text: str) -> dict[str, Any]:
    """Assess whether extracted PDF page text is readable or needs vision_ocr."""
    non_ws = re.sub(r"\s+", "", raw_text)
    non_ws_len = len(non_ws)
    fffd_count = raw_text.count("\ufffd")
    ctrl_count = sum(
        1 for ch in raw_text
        if (ord(ch) < 32 and ch not in "\n\r\t") or (0x7F <= ord(ch) <= 0x9F)
    )
    pua_count = sum(1 for ch in raw_text if 0xE000 <= ord(ch) <= 0xF8FF)
    cyr_count = len(re.findall(r"[А-Яа-яЁё]", raw_text))
    cyr_ratio = cyr_count / max(non_ws_len, 1)

    reasons: list[str] = []
    if non_ws_len < 50:
        reasons.append(f"too_short({non_ws_len})")
    if fffd_count >= 3 or (non_ws_len > 0 and fffd_count / non_ws_len > 0.02):
        reasons.append(f"replacement_chars({fffd_count})")
    if non_ws_len > 0 and (ctrl_count + pua_count) / non_ws_len > 0.02:
        reasons.append(f"garbage_glyphs({ctrl_count + pua_count})")
    if non_ws_len >= 50 and cyr_ratio < 0.10:
        reasons.append(f"low_cyrillic_ratio({cyr_ratio:.2f})")

    return {
        "ok": len(reasons) == 0,
        "non_ws_len": non_ws_len,
        "fffd_count": fffd_count,
        "ctrl_or_pua": ctrl_count + pua_count,
        "cyr_ratio": round(cyr_ratio, 3),
        "reasons": reasons,
    }


def _dedupe_rects(rects: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Remove duplicate or nearly-identical bounding boxes."""
    kept: list[pymupdf.Rect] = []
    for r in sorted(rects, key=lambda x: (round(x.y0, 1), round(x.x0, 1), -x.get_area())):
        duplicate = False
        for k in kept:
            inter = r & k
            if not inter.is_empty:
                min_area = min(r.get_area(), k.get_area())
                if min_area > 0 and inter.get_area() / min_area > 0.90:
                    duplicate = True
                    break
        if not duplicate:
            kept.append(r)
    return kept


def extract_page_assets(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    page_num: int,
    page_img_path: Path,
    assets_dir: Path,
    render_dpi: int,
) -> list[dict[str, Any]]:
    """Extract raster images (>=60x60) and vector drawings (>=70x70pt) from a PDF page."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    found: list[dict[str, Any]] = []

    raster_idx = 0
    for img_info in page.get_images(full=True):
        xref = img_info[0]
        try:
            base = doc.extract_image(xref)
        except Exception:
            continue
        w = int(base.get("width", 0))
        h = int(base.get("height", 0))
        if w < MIN_RASTER_PX or h < MIN_RASTER_PX:
            continue
        raster_idx += 1
        ext = base.get("ext", "png")
        out_path = assets_dir / f"page_{page_num:03d}_img_{raster_idx:02d}.{ext}"
        out_path.write_bytes(base["image"])
        found.append({
            "page": page_num,
            "kind": "raster",
            "path": out_path.as_posix(),
            "width_px": w,
            "height_px": h,
            "xref": xref,
        })

    raw_clusters = [
        r for r in page.cluster_drawings()
        if r.width >= MIN_DRAWING_PT and r.height >= MIN_DRAWING_PT
    ]
    clusters = _dedupe_rects(raw_clusters)
    if clusters:
        scale = render_dpi / 72.0
        with Image.open(page_img_path) as page_im:
            im_w, im_h = page_im.size
            for draw_idx, rect in enumerate(clusters, start=1):
                padded = pymupdf.Rect(
                    max(page.rect.x0, rect.x0 - DRAWING_PAD_PT),
                    max(page.rect.y0, rect.y0 - DRAWING_PAD_PT),
                    min(page.rect.x1, rect.x1 + DRAWING_PAD_PT),
                    min(page.rect.y1, rect.y1 + DRAWING_PAD_PT),
                )
                crop_box = (
                    max(0, int(round((padded.x0 - page.rect.x0) * scale))),
                    max(0, int(round((padded.y0 - page.rect.y0) * scale))),
                    min(im_w, int(round((padded.x1 - page.rect.x0) * scale))),
                    min(im_h, int(round((padded.y1 - page.rect.y0) * scale))),
                )
                if crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
                    continue
                cropped = page_im.crop(crop_box)
                out_path = assets_dir / f"page_{page_num:03d}_draw_{draw_idx:02d}.png"
                cropped.save(out_path, format="PNG", optimize=True)
                found.append({
                    "page": page_num,
                    "kind": "vector_crop",
                    "path": out_path.as_posix(),
                    "width_pt": round(rect.width, 1),
                    "height_pt": round(rect.height, 1),
                    "width_px": cropped.width,
                    "height_px": cropped.height,
                })

    return found


def build_pdf_chunks(
    page_paths: list[Path],
    doc_id: str,
    chunks_dir: Path,
    dpi: int = VISION_OCR_DPI,
    chunk_size: int = CHUNK_PAGES,
    overlap: int = CHUNK_OVERLAP,
    max_bytes: int = MAX_CHUNK_PDF_BYTES,
) -> list[dict[str, Any]]:
    """Combine page JPEGs into 4-page overlapping PDF chunks strictly under 3 MB."""
    chunks_dir.mkdir(parents=True, exist_ok=True)
    n = len(page_paths)
    if n == 0:
        return []

    step = max(1, chunk_size - overlap)
    ranges: list[tuple[int, int]] = []
    start = 0
    while start < n:
        end = min(n, start + chunk_size)
        ranges.append((start, end))
        if end >= n:
            break
        start += step

    chunks: list[dict[str, Any]] = []
    for chunk_idx, (s, e) in enumerate(ranges, start=1):
        chunk_path = chunks_dir / f"{doc_id}_chunk_{chunk_idx:02d}.pdf"
        slice_paths = page_paths[s:e]

        quality = 85
        scale = 1.0
        pdf_bytes = b""
        while True:
            out_doc = pymupdf.open()
            for p_path in slice_paths:
                with Image.open(p_path) as im:
                    rgb = im.convert("RGB") if im.mode != "RGB" else im
                    if scale < 1.0:
                        rgb = rgb.resize(
                            (max(1, int(rgb.width * scale)), max(1, int(rgb.height * scale))),
                            Image.Resampling.LANCZOS,
                        )
                    w_pt = rgb.width * 72.0 / dpi
                    h_pt = rgb.height * 72.0 / dpi
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
                    img_bytes = buf.getvalue()

                pdf_page = out_doc.new_page(width=w_pt, height=h_pt)
                pdf_page.insert_image(pdf_page.rect, stream=img_bytes)

            pdf_bytes = out_doc.tobytes(garbage=4, deflate=True)
            out_doc.close()

            if len(pdf_bytes) < max_bytes:
                break
            if quality > 50:
                quality -= 10
            elif scale > 0.65:
                scale *= 0.85
            else:
                break

        chunk_path.write_bytes(pdf_bytes)
        chunks.append({
            "chunk_index": chunk_idx,
            "path": chunk_path.as_posix(),
            "pages": list(range(s + 1, e + 1)),
            "size_bytes": len(pdf_bytes),
        })

    return chunks


def convert_djvu_to_jpegs(
    djvu_path: Path,
    pages_dir: Path,
    ddjvu_exe: str,
    dpi: int = VISION_OCR_DPI,
) -> list[Path]:
    """Decode a .djvu file via ddjvu into per-page JPEGs under 1 MB."""
    pages_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_tiff = Path(tmp_dir) / "rendered.tiff"
        cmd = [ddjvu_exe, "-format=tiff", f"-scale={dpi}", str(djvu_path), str(tmp_tiff)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not tmp_tiff.is_file():
            raise RuntimeError(
                f"ddjvu failed for {djvu_path.name} (code {proc.returncode}): {proc.stderr.strip()}"
            )

        saved_pages: list[Path] = []
        with Image.open(tmp_tiff) as tiff_im:
            for idx, frame in enumerate(ImageSequence.Iterator(tiff_im), start=1):
                out_path = pages_dir / f"page_{idx:03d}.jpg"
                save_jpeg_under_limit(
                    frame.copy(),
                    out_path,
                    initial_quality=85,
                    max_bytes=MAX_PAGE_JPEG_BYTES,
                )
                saved_pages.append(out_path)
        return saved_pages


def _cached_entry_valid(entry: dict[str, Any], src_path: Path) -> bool:
    """Check whether a cached manifest entry matches source file stats and has all outputs."""
    stat = src_path.stat()
    fp = entry.get("fingerprint", {})
    if fp.get("size") != stat.st_size or fp.get("mtime_ns") != stat.st_mtime_ns:
        return False

    required_paths: list[str] = []
    required_paths.extend(entry.get("pages", []))
    for asset in entry.get("assets", []):
        required_paths.append(asset["path"])
    if entry.get("stream") == "pdf_text":
        if not entry.get("text_path"):
            return False
        required_paths.append(entry["text_path"])
    elif entry.get("stream") == "vision_ocr":
        chunks = entry.get("chunks", [])
        if not chunks:
            return False
        for ch in chunks:
            required_paths.append(ch["path"])
    else:
        return False

    return all(Path(p).is_file() for p in required_paths)


def _clean_doc_outputs(doc_id: str) -> None:
    """Remove stale generated directories/files for a document before reprocessing."""
    for d in (PAGES_DIR / doc_id, ASSETS_DIR / doc_id):
        if d.exists():
            shutil.rmtree(d)
    txt_file = PDF_TEXT_DIR / f"{doc_id}.txt"
    if txt_file.exists():
        txt_file.unlink()
    for ch in CHUNKS_DIR.glob(f"{doc_id}_chunk_*.pdf"):
        ch.unlink()


def process_pdf(src_path: Path, doc_id: str, meta: dict[str, Any]) -> dict[str, Any]:
    """Process one PDF into either pdf_text or vision_ocr stream."""
    _clean_doc_outputs(doc_id)
    doc_pages_dir = PAGES_DIR / doc_id
    doc_assets_dir = ASSETS_DIR / doc_id
    doc_pages_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(src_path)
    page_count = len(doc)
    page_paths: list[Path] = []
    structured_pages: list[str] = []
    bad_pages: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []

    try:
        for i, page in enumerate(doc):
            pnum = i + 1
            raw_txt = page.get_text("text")
            qual = evaluate_page_text_quality(raw_txt)
            if not qual["ok"]:
                bad_pages.append({"page": pnum, **qual})

            structured_pages.append(f"--- PAGE {pnum} ---\n{extract_structured_page_text(page)}")

            page_jpg = doc_pages_dir / f"page_{pnum:03d}.jpg"
            render_pdf_page_jpeg(page, page_jpg, dpi=PDF_TEXT_DPI)
            page_paths.append(page_jpg)

            page_assets = extract_page_assets(
                doc, page, pnum, page_jpg, doc_assets_dir, render_dpi=PDF_TEXT_DPI
            )
            assets.extend(page_assets)

        needs_vision = len(bad_pages) > 0
        stat = src_path.stat()
        base_entry: dict[str, Any] = {
            "doc_id": doc_id,
            "source_file": src_path.as_posix(),
            "filename": src_path.name,
            "source_format": "pdf",
            "page_count": page_count,
            "metadata": meta,
            "pages": [p.as_posix() for p in page_paths],
            "assets": assets,
            "bad_pages": bad_pages,
            "fingerprint": {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns},
        }

        if not needs_vision:
            PDF_TEXT_DIR.mkdir(parents=True, exist_ok=True)
            txt_path = PDF_TEXT_DIR / f"{doc_id}.txt"
            txt_path.write_text("\n\n".join(structured_pages) + "\n", encoding="utf-8")
            base_entry["stream"] = "pdf_text"
            base_entry["text_path"] = txt_path.as_posix()
            return base_entry

        # Re-render pages at vision_ocr DPI (160-180 DPI, <1 MB) and build 4-page PDF chunks
        for i, page in enumerate(doc):
            pnum = i + 1
            page_jpg = doc_pages_dir / f"page_{pnum:03d}.jpg"
            render_pdf_page_jpeg(
                page, page_jpg, dpi=VISION_OCR_DPI, max_bytes=MAX_PAGE_JPEG_BYTES
            )

        chunks = build_pdf_chunks(page_paths, doc_id, CHUNKS_DIR, dpi=VISION_OCR_DPI)
        base_entry["stream"] = "vision_ocr"
        base_entry["chunks"] = chunks
        return base_entry
    finally:
        doc.close()


def process_djvu(
    src_path: Path, doc_id: str, meta: dict[str, Any], ddjvu_exe: str
) -> dict[str, Any]:
    """Process one .djvu file into vision_ocr page JPEGs and 4-page PDF chunks."""
    _clean_doc_outputs(doc_id)
    doc_pages_dir = PAGES_DIR / doc_id
    page_paths = convert_djvu_to_jpegs(src_path, doc_pages_dir, ddjvu_exe, dpi=VISION_OCR_DPI)
    chunks = build_pdf_chunks(page_paths, doc_id, CHUNKS_DIR, dpi=VISION_OCR_DPI)
    stat = src_path.stat()
    return {
        "doc_id": doc_id,
        "source_file": src_path.as_posix(),
        "filename": src_path.name,
        "source_format": "djvu",
        "page_count": len(page_paths),
        "metadata": meta,
        "pages": [p.as_posix() for p in page_paths],
        "assets": [],
        "chunks": chunks,
        "stream": "vision_ocr",
        "fingerprint": {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns},
    }


def load_cached_manifest() -> dict[str, dict[str, Any]]:
    """Load existing manifest entries keyed by source_file."""
    if not MANIFEST_PATH.is_file():
        return {}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    by_source: dict[str, dict[str, Any]] = {}
    for key in ("pdf_text_jobs", "vision_ocr_jobs"):
        for item in data.get(key, []):
            src = item.get("source_file")
            if src:
                by_source[src] = item
    return by_source


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Phystech files into text and vision_ocr streams.")
    parser.add_argument("--force", action="store_true", help="Ignore cache and reprocess all files.")
    args = parser.parse_args()

    if not RAW_DIR.is_dir():
        print(f"ERROR: Directory not found: {RAW_DIR}")
        return 1

    for d in (WORK_DIR, PAGES_DIR, PDF_TEXT_DIR, ASSETS_DIR, CHUNKS_DIR):
        d.mkdir(parents=True, exist_ok=True)

    files = sorted(
        p for p in RAW_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".pdf", ".djvu"}
    )
    ddjvu_exe = find_ddjvu()
    cached_by_source = {} if args.force else load_cached_manifest()

    existing_ids: set[str] = set()
    pdf_text_jobs: list[dict[str, Any]] = []
    vision_ocr_jobs: list[dict[str, Any]] = []
    pending_djvu: list[str] = []
    cache_hits = 0

    for src_path in files:
        doc_id = make_doc_id(src_path.name, existing_ids)
        meta = parse_filename_metadata(src_path.name)
        src_key = src_path.as_posix()

        cached = cached_by_source.get(src_key)
        if cached and cached.get("doc_id") == doc_id and _cached_entry_valid(cached, src_path):
            cache_hits += 1
            entry = cached
            print(f"[CACHE] {src_path.name} -> {entry['stream']}")
        elif src_path.suffix.lower() == ".pdf":
            print(f"[PDF]   {src_path.name} ...", end=" ", flush=True)
            entry = process_pdf(src_path, doc_id, meta)
            print(
                f"{entry['stream']} (pages={entry['page_count']}, assets={len(entry['assets'])})"
            )
        else:
            if not ddjvu_exe:
                pending_djvu.append(src_path.name)
                print(f"[SKIP]  {src_path.name} (ddjvu not found)")
                continue
            print(f"[DJVU]  {src_path.name} ...", end=" ", flush=True)
            entry = process_djvu(src_path, doc_id, meta, ddjvu_exe)
            print(f"vision_ocr (pages={entry['page_count']}, chunks={len(entry['chunks'])})")

        if entry["stream"] == "pdf_text":
            pdf_text_jobs.append(entry)
        else:
            vision_ocr_jobs.append(entry)

    total_chunks = sum(len(j.get("chunks", [])) for j in vision_ocr_jobs)
    total_assets_pdf_text = sum(len(j.get("assets", [])) for j in pdf_text_jobs)
    total_assets_all_pdfs = sum(
        len(j.get("assets", [])) for j in (pdf_text_jobs + vision_ocr_jobs)
        if j.get("source_format") == "pdf"
    )
    pdf_vision_count = sum(1 for j in vision_ocr_jobs if j.get("source_format") == "pdf")
    djvu_vision_count = sum(1 for j in vision_ocr_jobs if j.get("source_format") == "djvu")

    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ddjvu_available": ddjvu_exe is not None,
        "ddjvu_path": ddjvu_exe,
        "pending_djvu_files": pending_djvu,
        "summary": {
            "total_source_files": len(files),
            "pdf_text_files": len(pdf_text_jobs),
            "vision_ocr_files": len(vision_ocr_jobs),
            "vision_ocr_from_pdf": pdf_vision_count,
            "vision_ocr_from_djvu": djvu_vision_count,
            "vision_ocr_chunks": total_chunks,
            "extracted_assets_total_pdfs": total_assets_all_pdfs,
            "extracted_assets_pdf_text": total_assets_pdf_text,
            "cache_hits": cache_hits,
        },
        "pdf_text_jobs": pdf_text_jobs,
        "vision_ocr_jobs": vision_ocr_jobs,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== SUMMARY ===")
    print(f"Total source files found : {len(files)}")
    print(f"PDF -> pdf_text stream   : {len(pdf_text_jobs)}")
    print(f"Vision OCR files         : {len(vision_ocr_jobs)} (PDF: {pdf_vision_count}, DJVU: {djvu_vision_count})")
    print(f"Vision OCR PDF chunks    : {total_chunks}")
    print(f"Extracted PDF assets     : {total_assets_all_pdfs} (in pdf_text: {total_assets_pdf_text})")
    print(f"Cache hits               : {cache_hits}")
    if pending_djvu:
        print(f"Pending .djvu (no ddjvu) : {len(pending_djvu)}")
    print(f"Manifest saved           : {MANIFEST_PATH.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
