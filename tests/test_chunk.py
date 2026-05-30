from __future__ import annotations

from brainrot.chunk.splitter import chunk_chapters
from brainrot.config import AppConfig
from brainrot.extract.pdf import Chapter


def test_chunk_sentences_respects_max_chars():
    config = AppConfig()
    config.chunking.max_chars = 80
    config.chunking.min_chars = 20
    chapters = [
        Chapter(
            id="ch01",
            title="Test",
            pages=[1],
            text="This is sentence one. This is sentence two. This is sentence three with more words.",
        )
    ]
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        chunks = chunk_chapters(chapters, config, Path(tmp))
        assert len(chunks) >= 1
        for chunk in chunks:
            assert chunk.char_count <= config.chunking.max_chars + 20
