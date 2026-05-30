import json
from pathlib import Path

root = next(Path("output").iterdir())
ch = json.loads((root / "text/chapters.json").read_text(encoding="utf-8"))
for c in ch["chapters"]:
    print(f"{c['id']}\t{len(c['text'])}\t{c['title'][:80]}")
