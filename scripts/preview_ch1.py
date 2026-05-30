import json
from pathlib import Path

root = next(Path("output").iterdir())
ch = json.loads((root / "text/chapters.json").read_text(encoding="utf-8"))
c = ch["chapters"][2]  # CHAPTER 1
Path("_preview_ch1.txt").write_text(c["text"][:2000], encoding="utf-8")
