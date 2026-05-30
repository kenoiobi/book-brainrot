from __future__ import annotations

import tempfile
from pathlib import Path

from rich.console import Console

from brainrot.manifest import PipelineManifest
from brainrot.utils import probe_duration, run_ffmpeg, save_json

console = Console()


def concat_segments(
    manifest: PipelineManifest,
    output_path: Path,
    metadata_path: Path | None = None,
    *,
    chapter_filter: set[str] | None = None,
) -> Path:
    segments = []
    chapter_offsets: list[dict] = []
    offset = 0.0
    last_chapter = None

    for entry in sorted(manifest.chunks, key=lambda c: c.index):
        if chapter_filter is not None and entry.chapter_id not in chapter_filter:
            continue
        if not entry.segment_path:
            continue
        seg = Path(entry.segment_path)
        if not seg.exists():
            raise FileNotFoundError(f"Missing segment: {seg}")
        segments.append(seg)
        if entry.chapter_id != last_chapter:
            chapter_offsets.append(
                {
                    "chapter_id": entry.chapter_id,
                    "start_seconds": offset,
                }
            )
            last_chapter = entry.chapter_id
        offset += entry.duration or probe_duration(seg)

    if not segments:
        raise ValueError("No rendered segments found to concatenate")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for seg in segments:
            escaped = str(seg.resolve()).replace("'", "'\\''")
            f.write(f"file '{escaped}'\n")
        list_path = f.name

    run_ffmpeg(
        [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            list_path,
            "-c",
            "copy",
            str(output_path),
        ]
    )
    Path(list_path).unlink(missing_ok=True)

    meta = {
        "total_duration": probe_duration(output_path),
        "segment_count": len(segments),
        "chapters": chapter_offsets,
        "output": str(output_path),
    }
    meta_path = metadata_path or output_path.parent / "metadata.json"
    save_json(meta_path, meta)
    console.print(f"[green]Final video:[/green] {output_path}")
    return output_path
