from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import fitz

from brainrot.config import AppConfig
from brainrot.utils import save_json


@dataclass
class Chapter:
    id: str
    title: str
    pages: list[int]
    text: str
    book_chapter: int | None = None


@dataclass
class PageBlock:
    page_num: int
    text: str
    max_font_size: float


# Standalone page numbers, roman numerals, ISBN, placeholders, etc.
NOISE_LINE = re.compile(
    r"^(?:"
    r"\d{1,4}|"
    r"[ivxlcdmIVXLCDM]{1,6}|"
    r"978[-\d]+|"
    r"\[FILL IN\].*|"
    r"revision history.*|"
    r"see http://oreilly\.com.*|"
    r"first edition|"
    r"printed in the united states.*|"
    r"copyright .*|"
    r"online editions are.*|"
    r"editors?:.*|"
    r"(production editor|copyeditor|proofreader|indexer|designer|illustrator):.*|"
    r"\d{4}-\d{2}-\d{2}:.*"
    r")$",
    re.IGNORECASE,
)

TOC_LINE = re.compile(r"\.{3,}\s*\d+\s*$")
CHAPTER_HEADING = re.compile(r"(?i)^CHAPTER\s+(\d+)\b")
PART_HEADING = re.compile(r"(?i)^PART\s+[IVXLC]+\b")
CONTENT_START = re.compile(r"(?i)^CHAPTER\s+1\b")


def _clean_text(text: str) -> str:
    text = re.sub(r"-\n(?=\w)", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r" +", " ", text)
    return text.strip()


def _clean_lines(text: str) -> str:
    kept: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if NOISE_LINE.match(stripped):
            continue
        if TOC_LINE.search(stripped):
            continue
        if stripped.lower() == "table of contents":
            continue
        kept.append(stripped)
    return _clean_text(" ".join(kept))


def _page_blocks(page: fitz.Page) -> PageBlock:
    blocks = page.get_text("dict")["blocks"]
    lines: list[str] = []
    max_size = 0.0
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            line_text = "".join(span.get("text", "") for span in spans)
            if line_text.strip():
                lines.append(line_text.strip())
                for span in spans:
                    max_size = max(max_size, float(span.get("size", 0)))
    return PageBlock(page.number + 1, "\n".join(lines), max_size)


def _find_content_start(page_blocks: list[PageBlock]) -> int:
    for i, pb in enumerate(page_blocks):
        if CONTENT_START.search(pb.text):
            return i
    return 0


def _is_part_divider(text: str) -> bool:
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return False
    if not PART_HEADING.match(lines[0]):
        return False
    return len(_clean_lines(text)) < 2500


def _parse_chapter_heading(text: str) -> tuple[int, str] | None:
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return None
    match = CHAPTER_HEADING.match(lines[0])
    if match:
        title = lines[0]
        if len(lines) > 1 and len(lines[1]) < 100 and not CHAPTER_HEADING.match(lines[1]):
            title = f"{lines[0]} {lines[1]}"
        return int(match.group(1)), title
    return None


def extract_pdf(pdf_path: Path, config: AppConfig, text_dir: Path) -> list[Chapter]:
    doc = fitz.open(pdf_path)
    page_blocks = [_page_blocks(page) for page in doc]
    doc.close()

    start = _find_content_start(page_blocks)
    page_blocks = page_blocks[start:]

    total_chars = sum(len(pb.text) for pb in page_blocks)
    if total_chars < 100:
        raise ValueError(
            "PDF appears to contain little or no extractable text. "
            "Scanned/image-only PDFs require OCR (not yet supported)."
        )

    chapters: list[Chapter] = []
    current_title = ""
    current_book_chapter: int | None = None
    current_pages: list[int] = []
    current_lines: list[str] = []
    chapter_num = 0

    def flush_chapter() -> None:
        nonlocal chapter_num
        if not current_lines and not current_pages:
            return
        text = _clean_lines("\n\n".join(current_lines))
        if not text:
            return
        chapter_num += 1
        chapters.append(
            Chapter(
                id=f"ch{chapter_num:02d}",
                title=current_title or f"Chapter {chapter_num}",
                pages=list(current_pages),
                text=text,
                book_chapter=current_book_chapter,
            )
        )

    for pb in page_blocks:
        if not pb.text.strip():
            continue
        if _is_part_divider(pb.text):
            continue

        heading = _parse_chapter_heading(pb.text)
        if heading:
            flush_chapter()
            book_num, title = heading
            current_title = title
            current_book_chapter = book_num
            current_pages = [pb.page_num]
            lines = pb.text.split("\n")
            remainder_lines: list[str] = []
            skipped = 0
            for line in lines:
                s = line.strip()
                if not s:
                    continue
                if skipped < 2 and (CHAPTER_HEADING.match(s) or (skipped == 1 and len(s) < 100)):
                    skipped += 1
                    continue
                remainder_lines.append(s)
            current_lines = ["\n".join(remainder_lines)] if remainder_lines else []
            continue

        if not current_lines:
            continue
        current_pages.append(pb.page_num)
        current_lines.append(pb.text)

    flush_chapter()

    if not chapters:
        all_text = _clean_lines("\n\n".join(pb.text for pb in page_blocks if pb.text.strip()))
        chapters = [Chapter(id="ch01", title="Full Book", pages=[pb.page_num for pb in page_blocks], text=all_text)]

    text_dir.mkdir(parents=True, exist_ok=True)
    chapters_data = {
        "chapters": [
            {
                "id": ch.id,
                "title": ch.title,
                "pages": ch.pages,
                "text": ch.text,
                "book_chapter": ch.book_chapter,
            }
            for ch in chapters
        ]
    }
    save_json(text_dir / "chapters.json", chapters_data)
    (text_dir / "full.txt").write_text(
        "\n\n".join(f"# {ch.title}\n\n{ch.text}" for ch in chapters),
        encoding="utf-8",
    )
    return chapters
