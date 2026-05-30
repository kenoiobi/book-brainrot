from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from brainrot.config import AppConfig, SubtitlesConfig


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


def _ass_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _escape_ass(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def build_ass_header(config: SubtitlesConfig, width: int, height: int) -> str:
    primary = "&H00FFFFFF"
    outline = "&H00000000"
    highlight = "&H0000FFFF"
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{config.font},{config.font_size},{primary},{highlight},{outline},&H80000000,0,0,0,0,100,100,0,0,1,{config.outline},1,5,40,40,0,1
Style: Highlight,{config.font},{config.font_size},{highlight},{primary},{outline},&H80000000,-1,0,0,0,100,100,0,0,1,{config.outline},1,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _subtitle_end_time(words: list[WordTiming], index: int) -> float:
    """End when the next word starts so captions never flash off between words."""
    current = words[index]
    if index + 1 < len(words):
        next_start = words[index + 1].start
        if next_start > current.start:
            return next_start
    return current.end


def words_to_ass(
    words: list[WordTiming],
    config: AppConfig,
    *,
    chunk_offset: float = 0.0,
) -> str:
    header = build_ass_header(config.subtitles, config.video.width, config.video.height)
    if not words:
        return header

    lines: list[str] = [header]

    if config.subtitles.highlight_words:
        group_size = max(1, config.subtitles.words_per_screen)
        for group_start in range(0, len(words), group_size):
            group = words[group_start : group_start + group_size]
            for active_idx, word in enumerate(group):
                global_idx = group_start + active_idx
                start = _ass_time(word.start + chunk_offset)
                end = _ass_time(_subtitle_end_time(words, global_idx) + chunk_offset)
                parts: list[str] = []
                for j, w in enumerate(group):
                    escaped = _escape_ass(w.word)
                    if j == active_idx:
                        parts.append(f"{{\\rHighlight}}{escaped}{{\\rDefault}}")
                    else:
                        parts.append(escaped)
                text = " ".join(parts)
                lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")
    else:
        sentence: list[WordTiming] = []
        for i, word in enumerate(words):
            sentence.append(word)
            ends_sentence = word.word.rstrip().endswith((".", "!", "?", "…"))
            is_last = i == len(words) - 1
            if ends_sentence or is_last:
                start = _ass_time(sentence[0].start + chunk_offset)
                end = _ass_time(sentence[-1].end + chunk_offset)
                text = _escape_ass(" ".join(w.word for w in sentence))
                lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")
                sentence = []

    return "\n".join(lines) + "\n"


def write_ass(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _normalize_word(word: str) -> str:
    return re.sub(r"\s+", " ", word).strip()


def _text_to_segments(text: str, duration: float) -> list[dict]:
    text = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    sentences = [s.strip() for s in sentences if s.strip()]
    if not sentences:
        return [{"text": text.strip(), "start": 0.0, "end": duration}]
    total_chars = sum(len(s) for s in sentences)
    segments: list[dict] = []
    t = 0.0
    for sentence in sentences:
        share = len(sentence) / total_chars if total_chars else 1 / len(sentences)
        seg_duration = duration * share
        segments.append({"text": sentence, "start": t, "end": t + seg_duration})
        t += seg_duration
    return segments


_align_model_cache: dict[str, tuple[object, object]] = {}


def preload_whisperx_align_model(*, device: str | None = None) -> str:
    """Load and cache the WhisperX align model once per process."""
    try:
        import torch
        import whisperx
    except ImportError as exc:
        raise ImportError(
            "WhisperX is required for alignment. Install with: pip install brainrot[align]"
        ) from exc

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device not in _align_model_cache:
        align_model, metadata = whisperx.load_align_model(language_code="en", device=device)
        _align_model_cache[device] = (align_model, metadata)
    return device


def align_with_whisperx(
    audio_path: Path,
    text: str,
    config: AppConfig,
    *,
    device: str | None = None,
) -> list[WordTiming]:
    try:
        import whisperx
    except ImportError as exc:
        raise ImportError(
            "WhisperX is required for alignment. Install with: pip install brainrot[align]"
        ) from exc

    device = preload_whisperx_align_model(device=device)

    duration = probe_duration_safe(audio_path)
    audio = whisperx.load_audio(str(audio_path))
    segments = _text_to_segments(text, duration)

    align_model, metadata = _align_model_cache[device]
    aligned = whisperx.align(
        segments,
        align_model,
        metadata,
        audio,
        device,
        return_char_alignments=False,
    )

    words: list[WordTiming] = []
    for segment in aligned.get("segments", []):
        for word_info in segment.get("words", []):
            word = word_info.get("word", "").strip()
            start = word_info.get("start")
            end = word_info.get("end")
            if not word or start is None or end is None:
                continue
            words.append(WordTiming(word=_normalize_word(word), start=float(start), end=float(end)))

    if not words:
        words = _fallback_word_timing(text, probe_duration_safe(audio_path))

    return words


def probe_duration_safe(path: Path) -> float:
    from brainrot.utils import probe_duration

    return probe_duration(path)


def _fallback_word_timing(text: str, duration: float) -> list[WordTiming]:
    text = re.sub(r"\s+", " ", text).strip()
    tokens = text.split()
    if not tokens:
        return []
    slot = duration / len(tokens)
    words: list[WordTiming] = []
    for i, token in enumerate(tokens):
        words.append(WordTiming(word=token, start=i * slot, end=(i + 1) * slot))
    return words


def simple_align_from_text(text: str, duration: float) -> list[WordTiming]:
    return _fallback_word_timing(text, duration)
