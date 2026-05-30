from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path

from brainrot.utils import probe_video_size, save_json

class StageStatus(str, Enum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


@dataclass
class ChunkManifestEntry:
    index: int
    chunk_id: str
    chapter_id: str
    text_path: str
    audio_path: str | None = None
    subs_path: str | None = None
    segment_path: str | None = None
    duration: float | None = None
    tts_engine: str | None = None
    tts_status: StageStatus = StageStatus.PENDING
    align_status: StageStatus = StageStatus.PENDING
    render_status: StageStatus = StageStatus.PENDING
    error: str | None = None


@dataclass
class PipelineManifest:
    book_id: str
    pdf_path: str
    chunks: list[ChunkManifestEntry] = field(default_factory=list)
    total_audio_duration: float = 0.0
    background_path: str | None = None
    video_width: int | None = None
    video_height: int | None = None

    def _existing_segment_size(self) -> tuple[int, int] | None:
        for entry in self.chunks:
            if not entry.segment_path:
                continue
            path = Path(entry.segment_path)
            if path.exists():
                return probe_video_size(path)
        return None

    def ensure_video_layout(self, width: int, height: int, manifest_path: Path) -> bool:
        """Reset align/render when output dimensions change. Returns True if layout changed."""
        if self.video_width == width and self.video_height == height:
            return False

        if self.video_width is None and self.video_height is None:
            existing = self._existing_segment_size()
            if existing == (width, height):
                self.video_width = width
                self.video_height = height
                self.save(manifest_path)
                return False
            if existing is not None:
                pass  # legacy wrong-size segments; fall through to reset
            else:
                self.video_width = width
                self.video_height = height
                self.save(manifest_path)
                return False
        for entry in self.chunks:
            entry.align_status = StageStatus.PENDING
            entry.subs_path = None
            entry.render_status = StageStatus.PENDING
            entry.segment_path = None
        self.video_width = width
        self.video_height = height
        self.save(manifest_path)
        return True

    def save(self, path: Path) -> None:
        data = asdict(self)
        for chunk in data["chunks"]:
            for key in ("tts_status", "align_status", "render_status"):
                chunk[key] = chunk[key].value if hasattr(chunk[key], "value") else chunk[key]
        save_json(path, data)

    @classmethod
    def load(cls, path: Path) -> PipelineManifest:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        chunks = []
        for c in data.get("chunks", []):
            chunks.append(
                ChunkManifestEntry(
                    index=c["index"],
                    chunk_id=c["chunk_id"],
                    chapter_id=c["chapter_id"],
                    text_path=c["text_path"],
                    audio_path=c.get("audio_path"),
                    subs_path=c.get("subs_path"),
                    segment_path=c.get("segment_path"),
                    duration=c.get("duration"),
                    tts_engine=c.get("tts_engine"),
                    tts_status=StageStatus(c.get("tts_status", "pending")),
                    align_status=StageStatus(c.get("align_status", "pending")),
                    render_status=StageStatus(c.get("render_status", "pending")),
                    error=c.get("error"),
                )
            )
        return cls(
            book_id=data["book_id"],
            pdf_path=data["pdf_path"],
            chunks=chunks,
            total_audio_duration=data.get("total_audio_duration", 0.0),
            background_path=data.get("background_path"),
            video_width=data.get("video_width"),
            video_height=data.get("video_height"),
        )

    def get_chunk(self, index: int) -> ChunkManifestEntry | None:
        for chunk in self.chunks:
            if chunk.index == index:
                return chunk
        return None
