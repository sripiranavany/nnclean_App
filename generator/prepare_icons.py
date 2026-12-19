"""One-off asset tool: pre-render the Material Symbols icons the banners use into small PNG masks.

The icon font is ~15 MB, so it is downloaded to .cache/ (git-ignored) and only the
needed icons are committed as assets/icons/<name>.png (white on transparent, 160 px).
Re-run after adding an icon name to config.json or brand.json:

    python prepare_icons.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
CACHE = BASE / ".cache"
OUT = BASE / "assets" / "icons"
REPO = "https://github.com/google/material-design-icons/raw/master/variablefont/"
NAME = "MaterialSymbolsRounded%5BFILL,GRAD,opsz,wght%5D"
SIZE = 160
FIXED = ["call", "mail", "language", "chat", "event_available", "task_alt", "cleaning_services"]


def _download(url: str, dest: Path) -> None:
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    dest.write_bytes(resp.content)


def ensure_font() -> tuple[Path, Path]:
    CACHE.mkdir(exist_ok=True)
    font, codepoints = CACHE / "MaterialSymbolsRounded.ttf", CACHE / "MaterialSymbolsRounded.codepoints"
    if not font.exists():
        _download(REPO + NAME + ".ttf", font)
    if not codepoints.exists():
        _download(REPO + NAME + ".codepoints", codepoints)
    return font, codepoints


def needed_icons() -> set[str]:
    config = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
    brand = json.loads((BASE / "assets" / "brand.json").read_text(encoding="utf-8"))
    calendar = json.loads((BASE / "seasonal_calendar.json").read_text(encoding="utf-8"))
    names = set(FIXED) | set(config.get("highlight_icons", []))
    for service in config["services"].values():
        names.add(service.get("icon", ""))
        names |= {f["icon"] for f in service.get("features", [])}
        names |= {h["icon"] for h in service.get("highlights", [])}
    for topic in calendar["topics"]:
        names |= {f["icon"] for f in topic.get("features", [])}
    names |= {s["icon"] for s in brand.get("seasons", {}).values()}
    return {n for n in names if n}


def render(font_path: Path, codepoint: int) -> Image.Image:
    font = ImageFont.truetype(str(font_path), int(SIZE * 0.9))
    font.set_variation_by_axes([1, 0, 48, 500])  # FILL, GRAD, opsz, wght
    img = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(img).text((SIZE / 2, SIZE / 2), chr(codepoint), font=font, fill=255, anchor="mm")
    return img


def main() -> int:
    font, cp_file = ensure_font()
    codepoints = {}
    for line in cp_file.read_text().splitlines():
        name, _, code = line.partition(" ")
        codepoints[name] = int(code, 16)
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in sorted(needed_icons()):
        if name not in codepoints:
            missing.append(name)
            continue
        render(font, codepoints[name]).save(OUT / f"{name}.png", optimize=True)
    print(f"rendered {len(list(OUT.glob('*.png')))} icons into {OUT}")
    if missing:
        print("unknown icon names (see fonts.google.com/icons):", ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
