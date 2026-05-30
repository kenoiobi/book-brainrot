from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.progress import Progress

from brainrot.align.whisperx_align import (
    align_with_whisperx,
    preload_whisperx_align_model,
    simple_align_from_text,
    words_to_ass,
    write_ass,
)
from brainrot.chunk.splitter import TextChunk, chunk_chapters
from brainrot.chapters import chapter_final_path, resolve_chapter_ids
from brainrot.config import AppConfig, EnvSettings, VideoFormat, background_video_path, book_id_from_pdf, load_config, project_paths
from brainrot.extract.pdf import extract_pdf
from brainrot.manifest import ChunkManifestEntry, PipelineManifest, StageStatus
from brainrot.progress_log import format_duration, format_eta
from brainrot.tts import load_chunks_from_dir, narrate_chunks
from brainrot.utils import probe_duration
from brainrot.video.background import build_background
from brainrot.video.compose import render_segments
from brainrot.video.concat import concat_segments

console = Console()


def _manifest_path(paths: dict[str, Path]) -> Path:
    return paths["manifests"] / "pipeline.json"


def init_manifest(pdf_path: Path, chunks: list[TextChunk], paths: dict[str, Path]) -> PipelineManifest:
    entries = [
        ChunkManifestEntry(
            index=c.index,
            chunk_id=c.chunk_id,
            chapter_id=c.chapter_id,
            text_path=str(paths["chunks"] / f"{c.chunk_id}.json"),
        )
        for c in chunks
    ]
    manifest = PipelineManifest(
        book_id=book_id_from_pdf(pdf_path),
        pdf_path=str(pdf_path.resolve()),
        chunks=entries,
    )
    manifest.save(_manifest_path(paths))
    return manifest


def load_or_create_manifest(pdf_path: Path, paths: dict[str, Path]) -> PipelineManifest:
    mp = _manifest_path(paths)
    if mp.exists():
        return PipelineManifest.load(mp)
    chunks = load_chunks_from_dir(paths["chunks"])
    return init_manifest(pdf_path, chunks, paths)


def run_extract(pdf_path: Path, config: AppConfig, paths: dict[str, Path]) -> list[TextChunk]:
    console.print("[bold]Stage 1:[/bold] Extracting PDF text...")
    chapters = extract_pdf(pdf_path, config, paths["text"])
    console.print(f"  Found {len(chapters)} chapter(s)")
    console.print("[bold]Stage 2:[/bold] Chunking text...")
    chunks = chunk_chapters(chapters, config, paths["chunks"])
    console.print(f"  Created {len(chunks)} chunk(s)")
    init_manifest(pdf_path, chunks, paths)
    return chunks


def run_align(
    chunks: list[TextChunk],
    config: AppConfig,
    paths: dict[str, Path],
    manifest: PipelineManifest,
    *,
    resume: bool = False,
    use_whisperx: bool = True,
    chapter_filter: set[str] | None = None,
) -> None:
    console.print("[bold]Stage 4:[/bold] Aligning subtitles...")
    paths["subs"].mkdir(parents=True, exist_ok=True)
    mp = _manifest_path(paths)

    pending = []
    for chunk in chunks:
        if chapter_filter is not None and chunk.chapter_id not in chapter_filter:
            continue
        entry = manifest.get_chunk(chunk.index)
        if entry is None or entry.tts_status != StageStatus.DONE or not entry.audio_path:
            continue
        if resume and entry.align_status == StageStatus.DONE and entry.subs_path:
            if Path(entry.subs_path).exists():
                continue
        pending.append(chunk)

    if not pending:
        console.print("[green]Align: all chunks already complete[/green]")
        return

    align_mode = "whisperx" if use_whisperx else "linear"
    pending_audio = sum(
        (manifest.get_chunk(c.index).duration or 0.0)
        for c in pending
        if manifest.get_chunk(c.index) is not None
    )
    console.print(
        f"  [cyan]Align[/cyan] {len(pending)} chunk(s), "
        f"{format_duration(pending_audio)} audio, mode={align_mode}"
    )

    align_device = "cpu"
    if use_whisperx:
        try:
            t0 = time.perf_counter()
            console.print("  [cyan]WhisperX:[/cyan] loading align model (once per run)...")
            align_device = preload_whisperx_align_model()
            console.print(
                f"  [green]WhisperX model ready[/green] on {align_device} "
                f"({format_duration(time.perf_counter() - t0)})"
            )
        except ImportError:
            console.print("[yellow]WhisperX unavailable; using linear fallback alignment[/yellow]")
            use_whisperx = False
            align_mode = "linear"

    stage_start = time.perf_counter()
    completed = 0

    def align_one(chunk: TextChunk) -> tuple[int, float, int, str]:
        entry = manifest.get_chunk(chunk.index)
        if entry is None or not entry.audio_path:
            raise ValueError(f"Chunk {chunk.index} missing audio")
        audio_path = Path(entry.audio_path)
        duration = entry.duration or probe_duration(audio_path)
        chunk_start = time.perf_counter()
        try:
            if use_whisperx:
                words = align_with_whisperx(audio_path, chunk.text, config)
            else:
                words = simple_align_from_text(chunk.text, duration)
        except ImportError:
            words = simple_align_from_text(chunk.text, duration)

        ass_content = words_to_ass(words, config)
        subs_path = paths["subs"] / f"{chunk.chunk_id}.ass"
        write_ass(subs_path, ass_content)
        entry.subs_path = str(subs_path)
        entry.align_status = StageStatus.DONE
        entry.error = None
        elapsed = time.perf_counter() - chunk_start
        return chunk.index, elapsed, len(words), align_mode

    with Progress() as progress:
        task = progress.add_task("Aligning...", total=len(pending))
        for chunk in pending:
            idx, elapsed, word_count, mode = align_one(chunk)
            completed += 1
            manifest.save(mp)
            progress.advance(task)
            entry = manifest.get_chunk(idx)
            audio_s = entry.duration if entry else 0.0
            console.print(
                f"  [align {completed}/{len(pending)}] {chunk.chunk_id} | "
                f"{audio_s:.1f}s audio | {word_count} words | {mode} | "
                f"took {format_duration(elapsed)} | "
                f"ETA {format_eta(completed, len(pending), time.perf_counter() - stage_start)}"
            )

    console.print(
        f"  [green]Align complete[/green] in {format_duration(time.perf_counter() - stage_start)}"
    )

    manifest.save(mp)


def run_pipeline(
    pdf_path: Path,
    backgrounds_dir: Path,
    *,
    config_path: Path | None = None,
    output_root: Path = Path("output"),
    resume: bool = False,
    tts_mode: str | None = None,
    chapters: list[int] | None = None,
    max_chunks: int | None = None,
    skip_whisperx: bool = False,
    video_format: VideoFormat | None = None,
) -> Path:
    config = load_config(config_path, video_format=video_format)
    if tts_mode:
        config.tts.mode = tts_mode  # type: ignore[assignment]

    paths = project_paths(pdf_path, output_root)
    for p in paths.values():
        p.mkdir(parents=True, exist_ok=True)

    env = EnvSettings()

    if not resume or not (paths["chunks"] / "index.json").exists():
        chunks = run_extract(pdf_path, config, paths)
    else:
        console.print("[cyan]Resuming: skipping extract/chunk[/cyan]")
        chunks = load_chunks_from_dir(paths["chunks"])

    manifest = load_or_create_manifest(pdf_path, paths)
    mp = _manifest_path(paths)
    if manifest.ensure_video_layout(config.video.width, config.video.height, mp):
        console.print(
            f"[yellow]Video layout changed to {config.video.width}x{config.video.height}; "
            "re-aligning subtitles and re-rendering segments[/yellow]"
        )

    chapter_filter: set[str] | None = None
    if chapters:
        chapter_filter = resolve_chapter_ids(paths, chapters)

    console.print("[bold]Stage 3:[/bold] Generating TTS...")
    narrate_chunks(
        chunks,
        config,
        env,
        paths["audio"],
        manifest,
        _manifest_path(paths),
        resume=resume,
        chapter_filter=chapter_filter,
        max_chunks=max_chunks,
    )
    manifest = PipelineManifest.load(_manifest_path(paths))

    run_align(
        chunks,
        config,
        paths,
        manifest,
        resume=resume,
        use_whisperx=not skip_whisperx,
        chapter_filter=chapter_filter,
    )
    manifest = PipelineManifest.load(_manifest_path(paths))

    total_duration = sum(c.duration or 0.0 for c in manifest.chunks if c.tts_status == StageStatus.DONE)
    if total_duration <= 0:
        raise RuntimeError("No audio generated; cannot build background video")

    console.print("[bold]Stage 5:[/bold] Preparing background video...")
    bg_path = background_video_path(paths["bg"], config)
    if config.background.mode == "single_loop":
        build_background(backgrounds_dir, bg_path, 0.0, config)
        manifest.background_path = str(bg_path)
        manifest.save(_manifest_path(paths))
    else:
        reuse_bg = (
            resume
            and manifest.background_path
            and Path(manifest.background_path) == bg_path
            and Path(manifest.background_path).exists()
            and probe_duration(Path(manifest.background_path)) >= total_duration - 1.0
        )
        if reuse_bg:
            console.print("[cyan]Using existing background video[/cyan]")
            bg_path = Path(manifest.background_path)
        else:
            build_background(
                backgrounds_dir, bg_path, total_duration, config, cache_dir=paths["bg"] / "normalized"
            )
            manifest.background_path = str(bg_path)
            manifest.save(_manifest_path(paths))

    console.print("[bold]Stage 6:[/bold] Composing segments...")
    render_segments(
        manifest,
        _manifest_path(paths),
        bg_path,
        paths["segments"],
        config,
        resume=resume,
        chapter_filter=chapter_filter,
    )
    manifest = PipelineManifest.load(_manifest_path(paths))

    console.print("[bold]Stage 7:[/bold] Concatenating final video...")
    final_path = chapter_final_path(paths["final"], chapters)
    return concat_segments(manifest, final_path, chapter_filter=chapter_filter)
