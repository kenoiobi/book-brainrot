from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from rich.console import Console
from rich.progress import Progress

from brainrot.chunk.splitter import TextChunk
from brainrot.config import AppConfig, EnvSettings
from brainrot.manifest import ChunkManifestEntry, PipelineManifest, StageStatus
from brainrot.tts.base import TTSEngine
from brainrot.tts.cloud import get_cloud_engine
from brainrot.tts.edge import EdgeTTS
from brainrot.tts.piper import PiperTTS, prefer_edge_fallback
from brainrot.utils import load_json, probe_duration

console = Console()


def get_local_engine(config: AppConfig) -> TTSEngine:
    if prefer_edge_fallback(config):
        console.print("[yellow]Using edge-tts (Piper unavailable or disabled)[/yellow]")
        return EdgeTTS(config)
    return PiperTTS(config)


def get_tts_engine(config: AppConfig, env: EnvSettings) -> TTSEngine:
    if config.tts.mode in ("cloud", "preview"):
        return get_cloud_engine(config, env)
    return get_local_engine(config)


def _synthesize_chunk(
    engine: TTSEngine,
    chunk: TextChunk,
    audio_dir: Path,
    manifest: PipelineManifest,
    manifest_path: Path,
) -> None:
    entry = manifest.get_chunk(chunk.index)
    if entry is None:
        raise ValueError(f"Missing manifest entry for chunk {chunk.index}")
    if entry.tts_status == StageStatus.DONE and entry.audio_path:
        audio_path = Path(entry.audio_path)
        if audio_path.exists():
            return

    audio_path = audio_dir / f"{chunk.chunk_id}.wav"
    try:
        engine.synthesize(chunk.text, audio_path)
        duration = probe_duration(audio_path)
        entry.audio_path = str(audio_path)
        entry.duration = duration
        entry.tts_engine = engine.name
        entry.tts_status = StageStatus.DONE
        entry.error = None
    except Exception as exc:
        entry.tts_status = StageStatus.FAILED
        entry.error = str(exc)
        manifest.save(manifest_path)
        raise


def narrate_chunks(
    chunks: list[TextChunk],
    config: AppConfig,
    env: EnvSettings,
    audio_dir: Path,
    manifest: PipelineManifest,
    manifest_path: Path,
    *,
    resume: bool = False,
    chapter_filter: set[str] | None = None,
    max_chunks: int | None = None,
) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    engine = get_tts_engine(config, env)

    work = chunks
    if chapter_filter:
        work = [c for c in work if c.chapter_id in chapter_filter]
    if max_chunks is not None:
        work = work[:max_chunks]

    pending = []
    for chunk in work:
        entry = manifest.get_chunk(chunk.index)
        if resume and entry and entry.tts_status == StageStatus.DONE:
            audio_path = Path(entry.audio_path) if entry.audio_path else None
            if audio_path and audio_path.exists():
                continue
        pending.append(chunk)

    if not pending:
        console.print("[green]TTS: all chunks already complete[/green]")
        return

    workers = 1 if config.tts.mode in ("cloud", "preview") else config.processing.parallel_tts

    with Progress() as progress:
        task = progress.add_task("Generating TTS...", total=len(pending))

        if workers <= 1:
            for chunk in pending:
                _synthesize_chunk(engine, chunk, audio_dir, manifest, manifest_path)
                manifest.save(manifest_path)
                progress.advance(task)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        _synthesize_chunk, engine, chunk, audio_dir, manifest, manifest_path
                    ): chunk
                    for chunk in pending
                }
                for future in as_completed(futures):
                    future.result()
                    manifest.save(manifest_path)
                    progress.advance(task)

    manifest.total_audio_duration = sum(c.duration or 0.0 for c in manifest.chunks)
    manifest.save(manifest_path)


def load_chunks_from_dir(chunks_dir: Path) -> list[TextChunk]:
    index = load_json(chunks_dir / "index.json")
    chunks: list[TextChunk] = []
    for cid in index["chunks"]:
        data = load_json(chunks_dir / f"{cid}.json")
        chunks.append(
            TextChunk(
                index=data["index"],
                chunk_id=data["chunk_id"],
                chapter_id=data["chapter_id"],
                chapter_title=data["chapter_title"],
                text=data["text"],
                char_count=data["char_count"],
                estimated_duration=data["estimated_duration"],
            )
        )
    return chunks
