# AGENTS.md — Brainrot

Guidance for AI agents working in this repository.

## What this project is

**Brainrot** is a Python CLI that turns PDF books into long-form videos: TTS narration, word-synced ASS subtitles, and looping gameplay backgrounds composited with FFmpeg.

Target use case: technical books with `CHAPTER N` headings (e.g. O'Reilly-style PDFs). Not a generic PDF parser.

## Architecture

```
PDF → extract/chunk → TTS → align (WhisperX) → render segments → concat → MP4
```

| Stage | Module | Output |
|-------|--------|--------|
| Extract | `src/brainrot/extract/pdf.py` | `output/<book>/text/chapters.json` |
| Chunk | `src/brainrot/chunk/splitter.py` | `output/<book>/chunks/chunk_NNNN.json` |
| TTS | `src/brainrot/tts/` | `output/<book>/audio/chunk_NNNN.wav` |
| Align | `src/brainrot/align/whisperx_align.py` | `output/<book>/subs/chunk_NNNN.ass` |
| Background | `src/brainrot/video/background.py` | `output/<book>/bg/loop_WxH.mp4` |
| Render | `src/brainrot/video/compose.py` | `output/<book>/segments/seg_NNNN.mp4` |
| Concat | `src/brainrot/video/concat.py` | `output/<book>/final/chapter_NN/book_video.mp4` |

State is tracked in `output/<book>/manifests/pipeline.json`. Stages support `--resume`.

## Key conventions

- **Config**: `config.yaml` + Pydantic models in `config.py`. Prefer extending config over hardcoding.
- **Chapter IDs**: Internal ids are `ch01`, `ch02`, …; `--chapters 2` maps to book chapter via `book_chapter` in `chapters.json` (`chapters.py`).
- **Video presets**: `video.format: desktop` → 1280×720; `mobile` → 1080×1920.
- **Encoder**: `video.encoder: amf | nvenc | cpu | auto`. AMD AMF for RX 580; WhisperX still needs NVIDIA CUDA.
- **Subtitles**: Fixed groups of `words_per_screen` (default 5). Each caption runs until the **next word starts** (no flash gaps). Never put raw `\n` in ASS dialogue text — collapse whitespace.
- **Background**: `single_loop` normalizes one clip once; segments loop it at compose time. Do not revert to multi-clip concat for long books.
- **Parallelism**: `parallel_render: 2` for AMF; align is single-threaded (WhisperX model cached per run).

## CLI cheat sheet

```powershell
.\.venv\Scripts\Activate.ps1
$pdf = "path\to\book.pdf"

# Full book or one chapter
brainrot run-all $pdf -b assets/backgrounds --chapters 2 --resume

# Stage-by-stage
brainrot extract $pdf
brainrot narrate $pdf --chapters 2 --resume
brainrot align $pdf --chapters 2 --resume
brainrot render $pdf -b assets/backgrounds --chapters 2 --resume
brainrot concat $pdf --chapters 2

# Quick smoke test
brainrot run-all samples/brainrot-test.pdf -b assets/backgrounds --skip-whisperx
```

Per-chapter final video: `output/<book-id>/final/chapter_02/book_video.mp4`.

## Windows gotchas

- **FFmpeg**: Must be on `PATH`. New terminals after `winget install Gyan.FFmpeg`; refresh with:
  `$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")`
- **Piper**: Often 404 on model download; default is `local_engine: edge` (edge-tts).
- **WhisperX**: CPU-only without NVIDIA GPU. Use `--skip-whisperx` for fast drafts.

## What not to commit

See `.gitignore`: `output/`, `models/`, `.env`, `*.mp4`, `*.pdf`, `*.wav`. Background clips are user-provided.

## Code style for agents

- Minimal diffs; match existing Typer/Rich patterns.
- No commits unless the user asks.
- Run commands yourself; don't only suggest them.
- When changing video dimensions or subtitle logic, expect `manifest.ensure_video_layout()` to invalidate align/render for affected chunks.
- PDF line wraps must become spaces, not `\n`, before chunking or ASS generation.

## Tests

```powershell
pytest tests/
```

## Common pitfalls (learned in production)

1. **Letterboxing**: Landscape clips + vertical canvas = black bars. Use `format: desktop` + `scale_mode: cover`.
2. **ASS newlines**: Mid-sentence PDF line breaks break subtitle events; normalize whitespace everywhere.
3. **Sliding subtitle window**: Use fixed word groups, not a per-word sliding window.
4. **WhisperX reload**: Model must be cached via `preload_whisperx_align_model()` — do not load per chunk.
5. **`extract.chapter_pattern` in config**: Defined but not wired; headings are hardcoded in `pdf.py` for now.
