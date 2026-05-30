from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from brainrot.config import AppConfig
from brainrot.extract.pdf import Chapter
from brainrot.utils import chunk_id, save_json


SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


@dataclass
class TextChunk:
    index: int
    chunk_id: str
    chapter_id: str
    chapter_title: str
    text: str
    char_count: int
    estimated_duration: float


def _split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text.strip())
    parts = SENTENCE_END.split(text)
    return [p.strip() for p in parts if p.strip()]


def chunk_chapters(
    chapters: list[Chapter],
    config: AppConfig,
    chunks_dir: Path,
) -> list[TextChunk]:
    chunks_dir.mkdir(parents=True, exist_ok=True)
    max_chars = config.chunking.max_chars
    min_chars = config.chunking.min_chars
    all_chunks: list[TextChunk] = []
    index = 1

    for chapter in chapters:
        sentences = _split_sentences(chapter.text)
        buffer = ""

        def flush_buffer(buf: str) -> None:
            nonlocal index
            if not buf.strip():
                return
            text = re.sub(r"\s+", " ", buf.strip())
            cid = chunk_id(index)
            estimated = len(text) / 14.0
            chunk = TextChunk(
                index=index,
                chunk_id=cid,
                chapter_id=chapter.id,
                chapter_title=chapter.title,
                text=text,
                char_count=len(text),
                estimated_duration=estimated,
            )
            all_chunks.append(chunk)
            save_json(
                chunks_dir / f"{cid}.json",
                {
                    "index": chunk.index,
                    "chunk_id": chunk.chunk_id,
                    "chapter_id": chunk.chapter_id,
                    "chapter_title": chunk.chapter_title,
                    "text": chunk.text,
                    "char_count": chunk.char_count,
                    "estimated_duration": chunk.estimated_duration,
                },
            )
            index += 1

        for sentence in sentences:
            candidate = f"{buffer} {sentence}".strip() if buffer else sentence
            if len(candidate) <= max_chars:
                buffer = candidate
                continue
            if buffer:
                flush_buffer(buffer)
                buffer = sentence
            else:
                flush_buffer(sentence[:max_chars])
                buffer = sentence[max_chars:].strip()

        if buffer:
            if len(buffer) < min_chars and all_chunks and all_chunks[-1].chapter_id == chapter.id:
                prev = all_chunks[-1]
                merged = f"{prev.text} {buffer}".strip()
                if len(merged) <= max_chars:
                    prev.text = merged
                    prev.char_count = len(merged)
                    prev.estimated_duration = len(merged) / 14.0
                    save_json(
                        chunks_dir / f"{prev.chunk_id}.json",
                        {
                            "index": prev.index,
                            "chunk_id": prev.chunk_id,
                            "chapter_id": prev.chapter_id,
                            "chapter_title": prev.chapter_title,
                            "text": prev.text,
                            "char_count": prev.char_count,
                            "estimated_duration": prev.estimated_duration,
                        },
                    )
                else:
                    flush_buffer(buffer)
            else:
                flush_buffer(buffer)

    save_json(
        chunks_dir / "index.json",
        {
            "total_chunks": len(all_chunks),
            "chunks": [c.chunk_id for c in all_chunks],
        },
    )
    return all_chunks
