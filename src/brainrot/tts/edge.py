from __future__ import annotations

import asyncio
from pathlib import Path

import edge_tts

from brainrot.config import AppConfig
from brainrot.tts.base import TTSEngine


class EdgeTTS(TTSEngine):
    name = "edge"

    def __init__(self, config: AppConfig) -> None:
        self.voice = config.tts.edge_voice

    def synthesize(self, text: str, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        asyncio.run(self._synthesize_async(text, output_path))

    async def _synthesize_async(self, text: str, output_path: Path) -> None:
        communicate = edge_tts.Communicate(text, self.voice)
        mp3_path = output_path.with_suffix(".mp3")
        await communicate.save(str(mp3_path))
        from brainrot.utils import run_ffmpeg

        run_ffmpeg(["-i", str(mp3_path), str(output_path)])
        mp3_path.unlink(missing_ok=True)
