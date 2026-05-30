from __future__ import annotations

import random
import tempfile
from pathlib import Path

from rich.console import Console

from brainrot.config import AppConfig
from brainrot.utils import load_json, probe_duration, run_ffmpeg, save_json
from brainrot.video.encode import ffmpeg_video_encode_args, resolved_encoder_label

console = Console()


def _list_clips(backgrounds_dir: Path) -> list[Path]:
    clips = sorted(backgrounds_dir.glob("*.mp4"))
    clips.extend(sorted(backgrounds_dir.glob("*.mov")))
    clips.extend(sorted(backgrounds_dir.glob("*.mkv")))
    if not clips:
        raise FileNotFoundError(
            f"No video clips found in {backgrounds_dir}. Add gameplay .mp4 files there."
        )
    return clips


def _pick_clip(clips: list[Path], config: AppConfig) -> Path:
    if config.background.clip:
        for clip in clips:
            if clip.name == config.background.clip:
                return clip
    rng = random.Random(config.background.shuffle_seed)
    return rng.choice(clips)


def _video_filter(config: AppConfig) -> str:
    w, h, fps = config.video.width, config.video.height, config.video.fps
    brightness = config.background.brightness
    if config.background.scale_mode == "cover":
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},"
            f"fps={fps},"
            f"eq=brightness={brightness}"
        )
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
        f"fps={fps},"
        f"eq=brightness={brightness}"
    )


def _normalize_clip(clip: Path, output: Path, config: AppConfig) -> None:
    vf = _video_filter(config)
    run_ffmpeg(
        [
            "-i",
            str(clip),
            "-an",
            "-vf",
            vf,
            *ffmpeg_video_encode_args(config),
            str(output),
        ]
    )


def prepare_loop_clip(
    backgrounds_dir: Path,
    output_path: Path,
    config: AppConfig,
) -> Path:
    """Normalize a single clip once; segments loop it at render time."""
    clips = _list_clips(backgrounds_dir)
    if config.background.clip:
        matches = [c for c in clips if c.name == config.background.clip]
        source = matches[0] if matches else _pick_clip(clips, config)
    else:
        source = _pick_clip(clips, config)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = output_path.parent / "background_meta.json"
    w, h = config.video.width, config.video.height
    if output_path.exists() and output_path.stat().st_size > 10_000 and meta_path.exists():
        meta = load_json(meta_path)
        if (
            meta.get("width") == w
            and meta.get("height") == h
            and meta.get("scale_mode") == config.background.scale_mode
            and meta.get("encoder") == config.video.encoder
            and meta.get("source_clip") == str(source.resolve())
        ):
            console.print(f"[cyan]Using cached loop clip:[/cyan] {output_path}")
            return output_path

    console.print(
        f"[cyan]Preparing {w}x{h} loop clip from[/cyan] {source.name} "
        f"({config.background.scale_mode}, {resolved_encoder_label(config)}) ..."
    )
    _normalize_clip(source, output_path, config)
    save_json(
        meta_path,
        {
            "mode": "single_loop",
            "output": str(output_path),
            "source_clip": str(source),
            "duration": probe_duration(output_path),
            "width": w,
            "height": h,
            "scale_mode": config.background.scale_mode,
            "encoder": config.video.encoder,
        },
    )
    console.print(f"[green]Loop clip ready:[/green] {output_path}")
    return output_path


def _concat_clips(clips: list[Path], output: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for clip in clips:
            escaped = str(clip.resolve()).replace("'", "'\\''")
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
            str(output),
        ]
    )
    Path(list_path).unlink(missing_ok=True)


def build_background(
    backgrounds_dir: Path,
    output_path: Path,
    target_duration: float,
    config: AppConfig,
    *,
    cache_dir: Path | None = None,
) -> Path:
    """Legacy: concat many clips to exact duration (slow for long books)."""
    if config.background.mode == "single_loop":
        return prepare_loop_clip(backgrounds_dir, output_path, config)

    clips = _list_clips(backgrounds_dir)
    rng = random.Random(config.background.shuffle_seed)
    rng.shuffle(clips)

    cache = cache_dir or output_path.parent / "normalized"
    cache.mkdir(parents=True, exist_ok=True)

    normalized: list[Path] = []
    total = 0.0
    cycle = 0

    console.print(f"[cyan]Building background video (~{target_duration:.1f}s)[/cyan]")

    while total < target_duration:
        for i, clip in enumerate(clips):
            norm_path = cache / f"norm_{cycle}_{i:03d}.mp4"
            if not norm_path.exists():
                _normalize_clip(clip, norm_path, config)
            normalized.append(norm_path)
            total += probe_duration(norm_path)
            if total >= target_duration:
                break
        cycle += 1

    concat_path = output_path.parent / "background_concat.mp4"
    _concat_clips(normalized, concat_path)

    run_ffmpeg(
        [
            "-i",
            str(concat_path),
            "-t",
            str(target_duration),
            "-c",
            "copy",
            str(output_path),
        ]
    )

    save_json(
        output_path.parent / "background_meta.json",
        {
            "mode": "concat",
            "target_duration": target_duration,
            "output": str(output_path),
            "source_clips": [str(c) for c in clips],
        },
    )
    console.print(f"[green]Background ready:[/green] {output_path}")
    return output_path
