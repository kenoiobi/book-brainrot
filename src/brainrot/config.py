from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


VideoFormat = Literal["desktop", "mobile"]

VIDEO_FORMAT_PRESETS: dict[VideoFormat, tuple[int, int]] = {
    "desktop": (1280, 720),
    "mobile": (1080, 1920),
}


VideoEncoderSetting = Literal["auto", "cpu", "amf", "nvenc"]


class VideoConfig(BaseModel):
    format: VideoFormat = "desktop"
    width: int = 1280
    height: int = 720
    fps: int = 30
    encoder: VideoEncoderSetting = "auto"
    crf: int = 23

    def sync_from_format(self) -> None:
        self.width, self.height = VIDEO_FORMAT_PRESETS[self.format]


class SubtitlesConfig(BaseModel):
    font: str = "Arial"
    font_size: int = 48
    alignment: Literal["center"] = "center"
    outline: int = 3
    highlight_words: bool = True
    words_per_screen: int = 5


class TTSConfig(BaseModel):
    mode: Literal["local", "cloud", "preview"] = "local"
    local_engine: Literal["piper", "edge"] = "piper"
    voice: str = "en_US-lessac-medium"
    edge_voice: str = "en-US-AriaNeural"
    cloud_provider: Literal["openai", "elevenlabs"] = "openai"
    cloud_voice: str = "alloy"


class ChunkingConfig(BaseModel):
    max_chars: int = 1000
    min_chars: int = 500


class ExtractConfig(BaseModel):
    chapter_pattern: str = r"(?i)^(chapter|part|book)\s+\d+"


class ProcessingConfig(BaseModel):
    parallel_render: int = 2
    parallel_tts: int = 2
    align_model: str = "base"


class BackgroundConfig(BaseModel):
    mode: Literal["single_loop", "concat"] = "single_loop"
    clip: str = ""  # optional filename in assets/backgrounds; random if empty
    scale_mode: Literal["cover", "contain"] = "cover"
    brightness: float = -0.05
    shuffle_seed: int = 42


class AppConfig(BaseModel):
    video: VideoConfig = Field(default_factory=VideoConfig)
    subtitles: SubtitlesConfig = Field(default_factory=SubtitlesConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    chunking: ChunkingConfig = Field(default_factory=ChunkingConfig)
    extract: ExtractConfig = Field(default_factory=ExtractConfig)
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    background: BackgroundConfig = Field(default_factory=BackgroundConfig)


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str = ""
    elevenlabs_api_key: str = ""


def load_config(
    path: Path | None = None,
    *,
    video_format: VideoFormat | None = None,
) -> AppConfig:
    config_path = path or Path("config.yaml")
    if not config_path.exists():
        cfg = AppConfig()
    else:
        with config_path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        cfg = AppConfig.model_validate(data)
        video_section = data.get("video") or {}
        if "width" not in video_section and "height" not in video_section:
            cfg.video.sync_from_format()

    if video_format is not None:
        cfg.video.format = video_format
        cfg.video.sync_from_format()
    return cfg


def background_video_path(bg_dir: Path, config: AppConfig) -> Path:
    w, h = config.video.width, config.video.height
    if config.background.mode == "single_loop":
        return bg_dir / f"loop_{w}x{h}.mp4"
    return bg_dir / f"background_full_{w}x{h}.mp4"


def book_id_from_pdf(pdf_path: Path) -> str:
    return pdf_path.stem.replace(" ", "_").lower()


def project_paths(pdf_path: Path, output_root: Path = Path("output")) -> dict[str, Path]:
    book_id = book_id_from_pdf(pdf_path)
    root = output_root / book_id
    return {
        "root": root,
        "text": root / "text",
        "chunks": root / "chunks",
        "audio": root / "audio",
        "subs": root / "subs",
        "bg": root / "bg",
        "segments": root / "segments",
        "final": root / "final",
        "manifests": root / "manifests",
    }
