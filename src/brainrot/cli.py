from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from dotenv import load_dotenv
from rich.console import Console

from brainrot.chapters import chapter_final_path, resolve_chapter_ids
from brainrot.config import EnvSettings, VideoFormat, background_video_path, load_config, project_paths
from brainrot.manifest import PipelineManifest, StageStatus
from brainrot.pipeline import (
    _manifest_path,
    load_or_create_manifest,
    run_align,
    run_extract,
    run_pipeline,
)
from brainrot.tts import load_chunks_from_dir, narrate_chunks
from brainrot.video.background import build_background
from brainrot.video.compose import render_segments
from brainrot.video.concat import concat_segments

load_dotenv()
app = typer.Typer(no_args_is_help=True, help="PDF book to long-form video pipeline")
console = Console()


def _resolve_pdf(pdf: Path) -> Path:
    pdf = pdf.resolve()
    if not pdf.exists():
        raise typer.BadParameter(f"PDF not found: {pdf}")
    return pdf


def _chapter_filter(chapters: Optional[list[int]], paths: dict[str, Path] | None = None) -> set[str] | None:
    if not chapters:
        return None
    if paths is not None:
        return resolve_chapter_ids(paths, chapters)
    return {f"ch{n:02d}" for n in chapters}


def _parse_video_format(value: Optional[str]) -> VideoFormat | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized not in ("desktop", "mobile"):
        raise typer.BadParameter("Format must be 'desktop' (1280x720) or 'mobile' (1080x1920)")
    return normalized  # type: ignore[return-value]


@app.command()
def extract(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    config: Optional[Path] = typer.Option(None, "--config", "-c"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
) -> None:
    """Extract text from PDF and chunk for TTS."""
    pdf = _resolve_pdf(pdf)
    cfg = load_config(config)
    paths = project_paths(pdf, output)
    run_extract(pdf, cfg, paths)
    console.print("[green]Extract complete[/green]")


@app.command()
def narrate(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    config: Optional[Path] = typer.Option(None, "--config", "-c"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
    tts_mode: Optional[str] = typer.Option(None, "--tts-mode", help="local|cloud|preview"),
    chapters: Optional[list[int]] = typer.Option(None, "--chapters", help="Chapter numbers e.g. 1 2"),
    max_chunks: Optional[int] = typer.Option(None, "--max-chunks"),
    resume: bool = typer.Option(False, "--resume"),
) -> None:
    """Generate TTS audio for chunks."""
    pdf = _resolve_pdf(pdf)
    cfg = load_config(config)
    if tts_mode:
        cfg.tts.mode = tts_mode  # type: ignore[assignment]
    paths = project_paths(pdf, output)
    chunks = load_chunks_from_dir(paths["chunks"])
    manifest = load_or_create_manifest(pdf, paths)
    env = EnvSettings()
    narrate_chunks(
        chunks,
        cfg,
        env,
        paths["audio"],
        manifest,
        _manifest_path(paths),
        resume=resume,
        chapter_filter=_chapter_filter(chapters, paths),
        max_chunks=max_chunks,
    )
    console.print("[green]Narration complete[/green]")


@app.command()
def align(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    config: Optional[Path] = typer.Option(None, "--config", "-c"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
    resume: bool = typer.Option(False, "--resume"),
    skip_whisperx: bool = typer.Option(False, "--skip-whisperx"),
    chapters: Optional[list[int]] = typer.Option(None, "--chapters", help="Book chapter numbers e.g. 1 2"),
) -> None:
    """Generate synced ASS subtitles."""
    pdf = _resolve_pdf(pdf)
    cfg = load_config(config)
    paths = project_paths(pdf, output)
    chunks = load_chunks_from_dir(paths["chunks"])
    manifest = load_or_create_manifest(pdf, paths)
    run_align(
        chunks,
        cfg,
        paths,
        manifest,
        resume=resume,
        use_whisperx=not skip_whisperx,
        chapter_filter=_chapter_filter(chapters, paths),
    )
    console.print("[green]Alignment complete[/green]")


@app.command()
def render(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    backgrounds: Path = typer.Option(..., "--backgrounds", "-b", help="Gameplay clips folder"),
    config: Optional[Path] = typer.Option(None, "--config", "-c"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
    resume: bool = typer.Option(False, "--resume"),
    chapters: Optional[list[int]] = typer.Option(None, "--chapters", help="Book chapter numbers e.g. 1 2"),
    video_format: Optional[str] = typer.Option(
        None,
        "--format",
        "-f",
        help="Output layout: desktop (1280x720) or mobile (1080x1920)",
    ),
) -> None:
    """Build background and render video segments."""
    pdf = _resolve_pdf(pdf)
    cfg = load_config(config, video_format=_parse_video_format(video_format))
    paths = project_paths(pdf, output)
    manifest = load_or_create_manifest(pdf, paths)
    mp = _manifest_path(paths)
    chapter_filter = _chapter_filter(chapters, paths)

    if manifest.ensure_video_layout(cfg.video.width, cfg.video.height, mp):
        console.print(
            f"[yellow]Video layout set to {cfg.video.width}x{cfg.video.height}; "
            "re-aligning subtitles and re-rendering segments[/yellow]"
        )
        chunks = load_chunks_from_dir(paths["chunks"])
        run_align(
            chunks,
            cfg,
            paths,
            manifest,
            resume=False,
            use_whisperx=True,
            chapter_filter=chapter_filter,
        )
        manifest = PipelineManifest.load(mp)

    total = sum(
        c.duration or 0.0
        for c in manifest.chunks
        if c.tts_status == StageStatus.DONE
        and (chapter_filter is None or c.chapter_id in chapter_filter)
    )
    bg_path = background_video_path(paths["bg"], cfg)
    if (
        resume
        and manifest.background_path
        and Path(manifest.background_path) == bg_path
        and bg_path.exists()
    ):
        console.print(f"[cyan]Using existing background:[/cyan] {bg_path}")
    else:
        build_background(backgrounds, bg_path, total, cfg, cache_dir=paths["bg"] / "normalized")
        manifest.background_path = str(bg_path)
        manifest.save(_manifest_path(paths))

    render_segments(
        manifest,
        _manifest_path(paths),
        bg_path,
        paths["segments"],
        cfg,
        resume=resume,
        chapter_filter=chapter_filter,
    )
    console.print("[green]Render complete[/green]")


@app.command(name="concat")
def concat_cmd(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
    chapters: Optional[list[int]] = typer.Option(None, "--chapters", help="Book chapter numbers e.g. 1 2"),
) -> None:
    """Concatenate rendered segments into final video."""
    pdf = _resolve_pdf(pdf)
    paths = project_paths(pdf, output)
    manifest = PipelineManifest.load(_manifest_path(paths))
    chapter_filter = _chapter_filter(chapters, paths)
    final_path = chapter_final_path(paths["final"], chapters)
    final = concat_segments(manifest, final_path, chapter_filter=chapter_filter)
    console.print(f"[green]Done:[/green] {final}")


@app.command(name="run-all")
def run_all(
    pdf: Path = typer.Argument(..., help="Path to PDF book"),
    backgrounds: Path = typer.Option(..., "--backgrounds", "-b", help="Gameplay clips folder"),
    config: Optional[Path] = typer.Option(None, "--config", "-c"),
    output: Path = typer.Option(Path("output"), "--output", "-o"),
    resume: bool = typer.Option(False, "--resume"),
    tts_mode: Optional[str] = typer.Option(None, "--tts-mode", help="local|cloud|preview"),
    chapters: Optional[list[int]] = typer.Option(None, "--chapters"),
    max_chunks: Optional[int] = typer.Option(None, "--max-chunks"),
    skip_whisperx: bool = typer.Option(False, "--skip-whisperx"),
    video_format: Optional[str] = typer.Option(
        None,
        "--format",
        "-f",
        help="Output layout: desktop (1280x720) or mobile (1080x1920)",
    ),
) -> None:
    """Run the full PDF-to-video pipeline."""
    pdf = _resolve_pdf(pdf)
    if not backgrounds.exists():
        raise typer.BadParameter(f"Backgrounds folder not found: {backgrounds}")
    final = run_pipeline(
        pdf,
        backgrounds,
        config_path=config,
        output_root=output,
        resume=resume,
        tts_mode=tts_mode,
        chapters=chapters,
        max_chunks=max_chunks,
        skip_whisperx=skip_whisperx,
        video_format=_parse_video_format(video_format),
    )
    console.print(f"[bold green]Pipeline complete:[/bold green] {final}")


if __name__ == "__main__":
    app()
