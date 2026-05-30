from __future__ import annotations

import asyncio
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

from brainrot.config import AppConfig
from brainrot.tts.base import TTSEngine

PIPER_RELEASE = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2"
VOICES = {
    "en_US-lessac-medium": {
        "onnx": f"{PIPER_RELEASE}/en_US-lessac-medium.onnx",
        "json": f"{PIPER_RELEASE}/en_US-lessac-medium.onnx.json",
    }
}


def _models_dir() -> Path:
    return Path("models") / "piper"


def _piper_binary() -> Path:
    if sys.platform == "win32":
        return Path("models") / "piper" / "piper.exe"
    return Path("models") / "piper" / "piper"


def ensure_piper_model(voice: str) -> tuple[Path, Path]:
    if voice not in VOICES:
        raise ValueError(f"Unknown Piper voice '{voice}'. Available: {', '.join(VOICES)}")
    model_dir = _models_dir() / voice
    model_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = model_dir / f"{voice}.onnx"
    json_path = model_dir / f"{voice}.onnx.json"
    urls = VOICES[voice]
    if not onnx_path.exists():
        urlretrieve(urls["onnx"], onnx_path)
    if not json_path.exists():
        urlretrieve(urls["json"], json_path)
    return onnx_path, json_path


def ensure_piper_binary() -> Path:
    binary = _piper_binary()
    if binary.exists():
        return binary
    binary.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        archive = binary.parent / "piper_windows_amd64.zip"
        urlretrieve(f"{PIPER_RELEASE}/piper_windows_amd64.zip", archive)
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(binary.parent)
        archive.unlink(missing_ok=True)
        if not binary.exists():
            for candidate in binary.parent.rglob("piper.exe"):
                if candidate != binary:
                    candidate.replace(binary)
                    break
        if not binary.exists():
            raise RuntimeError("Piper binary not found after extraction")
    else:
        raise RuntimeError(
            "Piper binary auto-download is supported on Windows only. "
            "Install piper manually and place it at models/piper/piper"
        )
    return binary


class PiperTTS(TTSEngine):
    name = "piper"

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.binary = ensure_piper_binary()
        self.model, self.model_config = ensure_piper_model(config.tts.voice)

    def synthesize(self, text: str, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(self.binary),
            "--model",
            str(self.model),
            "--config",
            str(self.model_config),
            "--output_file",
            str(output_path),
        ]
        result = subprocess.run(
            cmd,
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if result.returncode != 0:
            raise RuntimeError(f"Piper TTS failed: {result.stderr[-2000:]}")


def piper_available() -> bool:
    try:
        ensure_piper_binary()
        ensure_piper_model("en_US-lessac-medium")
        return True
    except Exception:
        return False


def prefer_edge_fallback(config: AppConfig) -> bool:
    return config.tts.local_engine == "edge" or not piper_available()
