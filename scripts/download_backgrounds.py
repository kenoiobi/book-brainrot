"""Download royalty-free background clips for brainrot backgrounds.

Sources (all royalty-free for personal/commercial use per their licenses):
- Mixkit (Mixkit Free License) — gaming/abstract loops
- Wikimedia Commons — public domain / CC0 where noted

Note: We do NOT download copyrighted Minecraft/Subway Surfers gameplay.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/json",
}

# Mixkit category/list pages to harvest direct CDN mp4 links.
MIXKIT_PAGES = [
    "https://mixkit.co/free-stock-video/gaming/",
    "https://mixkit.co/free-stock-video/vertical/",
    "https://mixkit.co/free-stock-video/abstract/",
    "https://mixkit.co/free-stock-video/technology/",
]

# Known Mixkit direct URLs (stable CDN paths from their free library).
MIXKIT_DIRECT = [
    ("mixkit_gamer_playing", "https://assets.mixkit.co/videos/preview/mixkit-man-playing-a-game-on-a-computer-4289-large.mp4"),
    ("mixkit_neon_tunnel", "https://assets.mixkit.co/videos/preview/mixkit-abstract-neon-lights-tunnel-41575-large.mp4"),
    ("mixkit_digital_grid", "https://assets.mixkit.co/videos/preview/mixkit-digital-animation-of-futuristic-devices-99786-large.mp4"),
    ("mixkit_arcade_screen", "https://assets.mixkit.co/videos/preview/mixkit-people-playing-arcade-machine-4374-large.mp4"),
    ("mixkit_colorful_smoke", "https://assets.mixkit.co/videos/preview/mixkit-colorful-smoke-on-a-black-background-682-large.mp4"),
]

ASSET_PATTERN = re.compile(r"https://assets\.mixkit\.co/videos/[^\"'\\s>]+\.mp4")


def _download(client: httpx.Client, url: str, out: Path) -> None:
    with client.stream("GET", url) as resp:
        resp.raise_for_status()
        with out.open("wb") as f:
            for chunk in resp.iter_bytes():
                f.write(chunk)


def _harvest_mixkit_pages(client: httpx.Client) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for page in MIXKIT_PAGES:
        try:
            html = client.get(page).text
        except Exception as exc:
            print(f"skip page {page}: {exc}")
            continue
        for url in ASSET_PATTERN.findall(html):
            if url not in seen:
                seen.add(url)
                found.append(url)
    return found


def main() -> None:
    bg = Path(__file__).resolve().parents[1] / "assets" / "backgrounds"
    bg.mkdir(parents=True, exist_ok=True)
    manifest_path = bg / "sources.json"
    manifest: list[dict] = []

    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=180) as client:
        # Direct known-good Mixkit clips first.
        for name, url in MIXKIT_DIRECT:
            out = bg / f"{name}.mp4"
            if out.exists() and out.stat().st_size > 50_000:
                print(f"skip {name}")
                manifest.append({"file": out.name, "source": "mixkit", "url": url, "license": "Mixkit Free License"})
                continue
            try:
                print(f"downloading {name}...")
                _download(client, url, out)
                print(f"ok {out} ({out.stat().st_size // 1024} KB)")
                manifest.append({"file": out.name, "source": "mixkit", "url": url, "license": "Mixkit Free License"})
            except Exception as exc:
                print(f"fail {name}: {exc}")

        # Extra clips discovered from category pages.
        extra = _harvest_mixkit_pages(client)
        idx = 1
        for url in extra[:5]:
            name = f"mixkit_extra_{idx:02d}.mp4"
            out = bg / name
            if out.exists():
                idx += 1
                continue
            try:
                print(f"downloading {name}...")
                _download(client, url, out)
                print(f"ok {out} ({out.stat().st_size // 1024} KB)")
                manifest.append({"file": out.name, "source": "mixkit", "url": url, "license": "Mixkit Free License"})
                idx += 1
            except Exception as exc:
                print(f"fail {name}: {exc}")

    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"wrote {manifest_path} ({len(manifest)} clips)")


if __name__ == "__main__":
    main()
