import json
from pathlib import Path

root = next(Path("output").iterdir())
ch = json.loads((root / "text/chapters.json").read_text(encoding="utf-8"))
Path("_part1.txt").write_text(ch["chapters"][1]["text"], encoding="utf-8")
