from __future__ import annotations

import subprocess
from functools import lru_cache
from typing import Literal

from brainrot.config import AppConfig
from brainrot.utils import require_ffmpeg

VideoEncoderSetting = Literal["auto", "cpu", "amf", "nvenc"]


@lru_cache(maxsize=1)
def _available_hw_encoders() -> frozenset[str]:
    require_ffmpeg()
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=True,
    )
    found: set[str] = set()
    for name in ("h264_amf", "h264_nvenc"):
        if name in result.stdout:
            found.add(name)
    return frozenset(found)


def resolve_video_encoder(setting: VideoEncoderSetting) -> str:
    if setting == "cpu":
        return "libx264"
    if setting == "amf":
        return "h264_amf"
    if setting == "nvenc":
        return "h264_nvenc"

    available = _available_hw_encoders()
    if "h264_nvenc" in available:
        return "h264_nvenc"
    if "h264_amf" in available:
        return "h264_amf"
    return "libx264"


def resolved_encoder_label(config: AppConfig) -> str:
    codec = resolve_video_encoder(config.video.encoder)
    if codec == "libx264":
        return "libx264 (cpu)"
    if codec == "h264_amf":
        return "h264_amf (amd gpu)"
    if codec == "h264_nvenc":
        return "h264_nvenc (nvidia gpu)"
    return codec


def ffmpeg_video_encode_args(config: AppConfig) -> list[str]:
    codec = resolve_video_encoder(config.video.encoder)
    crf = config.video.crf

    if codec == "libx264":
        return [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
        ]
    if codec == "h264_amf":
        return [
            "-c:v",
            "h264_amf",
            "-usage",
            "transcoding",
            "-quality",
            "balanced",
            "-rc",
            "cqp",
            "-qp_i",
            str(crf),
            "-qp_p",
            str(crf),
            "-pix_fmt",
            "yuv420p",
        ]
    if codec == "h264_nvenc":
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            str(crf),
            "-b:v",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    raise ValueError(f"Unsupported video encoder: {codec}")
