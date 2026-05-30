# Brainrot — PDF Book to Long-Form Video Pipeline

Turn a PDF book into a long-running video with voice narration, centered synced subtitles, and gameplay-style background loops.

## Features

- **PDF extraction** with chapter detection (PyMuPDF)
- **Hybrid TTS**: Piper (offline) or edge-tts (fallback), plus optional cloud preview (OpenAI / ElevenLabs)
- **Word-synced subtitles** via WhisperX alignment (linear fallback if unavailable)
- **Gameplay backgrounds** — loop and shuffle your own clips
- **Resumable pipeline** — chunked processing with per-stage manifests

## Requirements

- Python 3.11+
- **FFmpeg** on `PATH`
- Optional: NVIDIA GPU + CUDA for faster WhisperX alignment
- Your own gameplay clips in `assets/backgrounds/`

## Install (Windows with winget)

Install system dependencies:

```powershell
winget install Python.Python.3.12 Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
```

Restart your terminal after install so `ffmpeg` is on `PATH`.

Create and use a virtual environment (recommended):

```powershell
cd brainrot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e .
pip install -e ".[align]"     # optional: WhisperX alignment
```

Copy `.env.example` to `.env` if using cloud TTS:

```powershell
copy .env.example .env
```

Every new terminal session:

```powershell
cd c:\Users\kayon\Desktop\programming\brainrot
.\.venv\Scripts\Activate.ps1
brainrot --help
```

## Quick Start

1. Place gameplay `.mp4` clips in `assets/backgrounds/`
2. Run the full pipeline:

```bash
brainrot run-all book.pdf --backgrounds assets/backgrounds/
```

Output: `output/<book-name>/final/book_video.mp4`

## CLI Commands

```bash
# Full pipeline (resumable)
brainrot run-all book.pdf --backgrounds assets/backgrounds/ --resume

# Individual stages
brainrot extract book.pdf
brainrot narrate book.pdf --tts-mode local
brainrot narrate book.pdf --tts-mode cloud --chapters 1   # preview one chapter
brainrot align book.pdf
brainrot render book.pdf --backgrounds assets/backgrounds/
brainrot concat book.pdf
```

### Useful flags

| Flag | Description |
|------|-------------|
| `--resume` | Skip completed chunks |
| `--tts-mode cloud` | Use OpenAI/ElevenLabs (requires API key) |
| `--chapters 1` | Limit to chapter 1 |
| `--max-chunks 5` | Process only first 5 chunks |
| `--skip-whisperx` | Use linear subtitle timing (no GPU/model needed) |

## Configuration

Edit [`config.yaml`](config.yaml):

```yaml
video:
  width: 1080
  height: 1920   # vertical; use 1920x1080 for horizontal

tts:
  mode: local
  local_engine: piper   # piper | edge
  voice: en_US-lessac-medium

subtitles:
  font_size: 48
  highlight_words: true
```

## Piper Setup

On first run with `local_engine: piper`, the pipeline auto-downloads:

- Piper binary (Windows) → `models/piper/piper.exe`
- Voice model → `models/piper/en_US-lessac-medium/`

On Linux/macOS, install [Piper](https://github.com/rhasspy/piper) manually and place the binary at `models/piper/piper`, or set `local_engine: edge` to use edge-tts instead.

## WhisperX Setup

For best subtitle sync:

```bash
pip install -e ".[align]"
```

GPU recommended. Without WhisperX, use `--skip-whisperx` for approximate linear timing.

## Output Layout

```
output/<book-id>/
├── text/chapters.json
├── chunks/chunk_0001.json
├── audio/chunk_0001.wav
├── subs/chunk_0001.ass
├── bg/background_full.mp4
├── segments/seg_0001.mp4
├── final/book_video.mp4
└── manifests/pipeline.json
```

## Legal Notice

You are responsible for:

- Rights to the PDF content you process
- Licensing of gameplay/background clips you provide

This tool does not download or supply copyrighted gameplay footage.

## Estimated Processing Time

For a ~300-page book (~8 hours of audio):

| Stage | Time (approx.) |
|-------|----------------|
| Local TTS (Piper, CPU) | 4–8 hours |
| WhisperX (GPU) | 1–3 hours |
| Video render (4 workers) | 2–4 hours |

Disk usage: ~50–100 MB per hour of final video.
