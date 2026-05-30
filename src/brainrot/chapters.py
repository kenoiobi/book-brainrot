from __future__ import annotations

from pathlib import Path

from brainrot.utils import load_json


def resolve_chapter_ids(paths: dict[str, Path], chapter_numbers: list[int]) -> set[str]:
    """Map book chapter numbers (e.g. 1 for CHAPTER 1) to internal chapter ids."""
    chapters_path = paths["text"] / "chapters.json"
    if not chapters_path.exists():
        return {f"ch{n:02d}" for n in chapter_numbers}

    data = load_json(chapters_path)
    ids: set[str] = set()
    for ch in data.get("chapters", []):
        book_ch = ch.get("book_chapter")
        if book_ch is not None and book_ch in chapter_numbers:
            ids.add(ch["id"])
    if ids:
        return ids
    return {f"ch{n:02d}" for n in chapter_numbers}


def chapter_final_path(final_dir: Path, chapters: list[int] | None) -> Path:
    """Per-chapter final video path; full book uses final/book_video.mp4."""
    if not chapters:
        return final_dir / "book_video.mp4"
    if len(chapters) == 1:
        return final_dir / f"chapter_{chapters[0]:02d}" / "book_video.mp4"
    label = "_".join(f"{n:02d}" for n in sorted(chapters))
    return final_dir / f"chapter_{label}" / "book_video.mp4"
