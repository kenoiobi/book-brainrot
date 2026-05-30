from __future__ import annotations

from pathlib import Path

import httpx
from openai import OpenAI

from brainrot.config import AppConfig, EnvSettings
from brainrot.tts.base import TTSEngine


class OpenAITTS(TTSEngine):
    name = "openai"

    def __init__(self, config: AppConfig, env: EnvSettings) -> None:
        if not env.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required for cloud TTS")
        self.client = OpenAI(api_key=env.openai_api_key)
        self.voice = config.tts.cloud_voice
        self.model = "tts-1"

    def synthesize(self, text: str, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        response = self.client.audio.speech.create(
            model=self.model,
            voice=self.voice,
            input=text,
            response_format="wav",
        )
        response.stream_to_file(str(output_path))


class ElevenLabsTTS(TTSEngine):
    name = "elevenlabs"

    def __init__(self, config: AppConfig, env: EnvSettings) -> None:
        if not env.elevenlabs_api_key:
            raise ValueError("ELEVENLABS_API_KEY is required for ElevenLabs TTS")
        self.api_key = env.elevenlabs_api_key
        self.voice = config.tts.cloud_voice

    def synthesize(self, text: str, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        voice_id = self.voice
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": text,
            "model_id": "eleven_multilingual_v2",
        }
        with httpx.Client(timeout=120.0) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            mp3_path = output_path.with_suffix(".mp3")
            mp3_path.write_bytes(response.content)
        from brainrot.utils import run_ffmpeg

        run_ffmpeg(["-i", str(mp3_path), str(output_path)])
        mp3_path.unlink(missing_ok=True)


def get_cloud_engine(config: AppConfig, env: EnvSettings) -> TTSEngine:
    if config.tts.cloud_provider == "elevenlabs":
        return ElevenLabsTTS(config, env)
    return OpenAITTS(config, env)
