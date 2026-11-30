"""Slice work/pdf_text/*.txt into 6-page overlapping chunks for subagent extraction."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

MANIFEST_PATH = Path("work/manifest.json")
TEXT_CHUNKS_DIR = Path("work/text_chunks")
EXTRACTED_DIR = Path("work/extracted")
OUT_MANIFEST_PATH = Path("work/text_chunks_manifest.json")

CHUNK_PAGES = 6
OVERLAP_PAGES = 1
PAGE_HEADER_RE = re.compile(r"^--- PAGE (\d+) ---\s*$", re.MULTILINE)


def split_pages(text: str) -> list[tuple[int, str]]:
    """Split extracted .txt into [(page_num, page_text_with_header), ...]."""
    matches = list(PAGE_HEADER_RE.finditer(text))
    if not matches:
        return []
    pages: list[tuple[int, str]] = []
    for idx, m in enumerate(matches):
        pnum = int(m.group(1))
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        pages.append((pnum, text[start:end].strip()))
    return pages


def main() -> int:
    if not MANIFEST_PATH.is_file():
        print(f"ERROR: {MANIFEST_PATH} not found")
        return 1

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    TEXT_CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)

    step = max(1, CHUNK_PAGES - OVERLAP_PAGES)
    chunks: list[dict[str, Any]] = []

    for job in manifest.get("pdf_text_jobs", []):
        doc_id = job["doc_id"]
        txt_path = Path(job["text_path"])
        if not txt_path.is_file():
            print(f"[WARN] Missing text file: {txt_path}")
            continue

        pages = split_pages(txt_path.read_text(encoding="utf-8"))
        n = len(pages)
        if n == 0:
            continue

        page_images_by_num = {i + 1: p for i, p in enumerate(job.get("pages", []))}
        assets_by_page: dict[int, list[dict[str, Any]]] = {}
        for a in job.get("assets", []):
            assets_by_page.setdefault(int(a["page"]), []).append(a)

        ranges: list[tuple[int, int]] = []
        start = 0
        while start < n:
            end = min(n, start + CHUNK_PAGES)
            ranges.append((start, end))
            if end >= n:
                break
            start += step

        for chunk_idx, (s, e) in enumerate(ranges, start=1):
            slice_pages = pages[s:e]
            pnums = [pnum for pnum, _ in slice_pages]
            chunk_id = f"{doc_id}_tchunk_{chunk_idx:02d}"
            chunk_txt_path = TEXT_CHUNKS_DIR / f"{chunk_id}.txt"
            chunk_txt_path.write_text(
                "\n\n".join(ptxt for _, ptxt in slice_pages) + "\n",
                encoding="utf-8",
            )

            chunk_assets: list[dict[str, Any]] = []
            for pnum in pnums:
                chunk_assets.extend(assets_by_page.get(pnum, []))

            chunk_page_images = {
                str(pnum): page_images_by_num[pnum]
                for pnum in pnums
                if pnum in page_images_by_num
            }

            chunks.append({
                "chunk_id": chunk_id,
                "doc_id": doc_id,
                "filename": job["filename"],
                "metadata": job.get("metadata", {}),
                "chunk_index": chunk_idx,
                "pages": pnums,
                "text_path": chunk_txt_path.as_posix(),
                "page_images": chunk_page_images,
                "assets": chunk_assets,
                "output_path": (EXTRACTED_DIR / f"{chunk_id}.json").as_posix(),
            })

    out = {
        "chunk_pages": CHUNK_PAGES,
        "overlap_pages": OVERLAP_PAGES,
        "total_chunks": len(chunks),
        "chunks": chunks,
    }
    OUT_MANIFEST_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Created {len(chunks)} text chunks -> {OUT_MANIFEST_PATH.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
