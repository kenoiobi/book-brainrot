from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.progress import Progress

from brainrot.config import AppConfig
from brainrot.manifest import PipelineManifest, StageStatus
from brainrot.progress_log import format_duration, format_eta
from brainrot.utils import probe_duration, run_ffmpeg, segment_id
from brainrot.video.encode import ffmpeg_video_encode_args, resolved_encoder_label

console = Console()


@dataclass
class RenderResult:
    index: int
    chunk_id: str
    audio_seconds: float
    encode_seconds: float
    segment_mb: float
    skipped: bool = False


def _ass_filter_path(ass_path: Path) -> str:
    resolved = ass_path.resolve()
    escaped = str(resolved).replace("\\", "/").replace(":", "\\:")
    return f"ass='{escaped}'"


def compose_segment(
    background_path: Path,
    audio_path: Path,
    ass_path: Path,
    output_path: Path,
    config: AppConfig,
    *,
    bg_offset: float = 0.0,
) -> None:
    duration = probe_duration(audio_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    args = ["-i", str(audio_path), "-t", str(duration)]
    if config.background.mode == "single_loop":
        args = [
            "-stream_loop",
            "-1",
            "-i",
            str(background_path),
            *args,
            "-vf",
            _ass_filter_path(ass_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
        ]
    else:
        args = [
            "-ss",
            str(bg_offset),
            "-i",
            str(background_path),
            *args,
            "-vf",
            _ass_filter_path(ass_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
        ]

    run_ffmpeg(
        [
            *args,
            *ffmpeg_video_encode_args(config),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(output_path),
        ]
    )


def _render_one(
    entry_index: int,
    manifest: PipelineManifest,
    manifest_path: Path,
    background_path: Path,
    bg_offsets: dict[int, float],
    segments_dir: Path,
    config: AppConfig,
) -> RenderResult:
    entry = manifest.get_chunk(entry_index)
    if entry is None:
        raise ValueError(f"Missing manifest entry {entry_index}")
    if entry.render_status == StageStatus.DONE and entry.segment_path:
        seg = Path(entry.segment_path)
        if seg.exists():
            audio_s = entry.duration or 0.0
            return RenderResult(
                index=entry_index,
                chunk_id=entry.chunk_id,
                audio_seconds=audio_s,
                encode_seconds=0.0,
                segment_mb=seg.stat().st_size / 1024 / 1024,
                skipped=True,
            )
    if not entry.audio_path or not entry.subs_path:
        raise ValueError(f"Chunk {entry_index} missing audio or subs")

    audio_path = Path(entry.audio_path)
    audio_s = entry.duration or probe_duration(audio_path)
    seg_path = segments_dir / f"{segment_id(entry.index)}.mp4"
    encode_start = time.perf_counter()
    compose_segment(
        background_path,
        audio_path,
        Path(entry.subs_path),
        seg_path,
        config,
        bg_offset=bg_offsets.get(entry.index, 0.0),
    )
    encode_seconds = time.perf_counter() - encode_start
    entry.segment_path = str(seg_path)
    entry.render_status = StageStatus.DONE
    entry.error = None
    manifest.save(manifest_path)
    return RenderResult(
        index=entry_index,
        chunk_id=entry.chunk_id,
        audio_seconds=audio_s,
        encode_seconds=encode_seconds,
        segment_mb=seg_path.stat().st_size / 1024 / 1024,
    )


def _log_render_result(result: RenderResult, completed: int, total: int, stage_elapsed: float) -> None:
    if result.skipped:
        console.print(
            f"  [render {completed}/{total}] {result.chunk_id} | "
            f"skipped (already done) | {result.segment_mb:.1f} MB"
        )
        return
    speed = result.encode_seconds / result.audio_seconds if result.audio_seconds > 0 else 0.0
    console.print(
        f"  [render {completed}/{total}] {result.chunk_id} | "
        f"{result.audio_seconds:.1f}s audio | "
        f"encode {format_duration(result.encode_seconds)} ({speed:.2f}x realtime) | "
        f"{result.segment_mb:.1f} MB | "
        f"ETA {format_eta(completed, total, stage_elapsed)}"
    )


def render_segments(
    manifest: PipelineManifest,
    manifest_path: Path,
    background_path: Path,
    segments_dir: Path,
    config: AppConfig,
    *,
    resume: bool = False,
    chapter_filter: set[str] | None = None,
) -> None:
    segments_dir.mkdir(parents=True, exist_ok=True)

    bg_offsets: dict[int, float] = {}
    offset = 0.0
    for entry in sorted(manifest.chunks, key=lambda c: c.index):
        bg_offsets[entry.index] = offset
        if entry.duration:
            offset += entry.duration

    pending = []
    for entry in manifest.chunks:
        if chapter_filter is not None and entry.chapter_id not in chapter_filter:
            continue
        if resume and entry.render_status == StageStatus.DONE and entry.segment_path:
            if Path(entry.segment_path).exists():
                continue
        if entry.tts_status != StageStatus.DONE or entry.align_status != StageStatus.DONE:
            continue
        pending.append(entry.index)

    if not pending:
        console.print("[green]Render: all segments already complete[/green]")
        return

    pending_audio = sum(
        (manifest.get_chunk(idx).duration or 0.0)
        for idx in pending
        if manifest.get_chunk(idx) is not None
    )
    workers = config.processing.parallel_render
    w, h = config.video.width, config.video.height
    console.print(
        f"  [cyan]Render[/cyan] {len(pending)} segment(s), "
        f"{format_duration(pending_audio)} audio, {w}x{h}, "
        f"{resolved_encoder_label(config)}, {workers} worker(s)"
    )

    stage_start = time.perf_counter()
    completed = 0

    with Progress() as progress:
        task = progress.add_task("Rendering segments...", total=len(pending))
        if workers <= 1:
            for idx in pending:
                result = _render_one(
                    idx, manifest, manifest_path, background_path, bg_offsets, segments_dir, config
                )
                completed += 1
                progress.advance(task)
                _log_render_result(result, completed, len(pending), time.perf_counter() - stage_start)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        _render_one,
                        idx,
                        manifest,
                        manifest_path,
                        background_path,
                        bg_offsets,
                        segments_dir,
                        config,
                    ): idx
                    for idx in pending
                }
                for future in as_completed(futures):
                    result = future.result()
                    completed += 1
                    progress.advance(task)
                    _log_render_result(result, completed, len(pending), time.perf_counter() - stage_start)

    manifest.save(manifest_path)
    console.print(
        f"  [green]Render complete[/green] in {format_duration(time.perf_counter() - stage_start)}"
    )
