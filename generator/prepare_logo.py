"""One-off asset tool: build assets/logo-mark.png and print the logo's dominant colours.

The published logo's tagline reads "Reinigung, Umzug & Maler, Gipser", and painting is
not offered, so the tagline box from brand.json is erased for use on banners.

    python prepare_logo.py            # write logo-mark.png
    python prepare_logo.py --colors   # also print dominant colours
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent / "assets"


def make_mark(brand: dict) -> Path:
    logo = brand["logo"]
    img = Image.open(ASSETS / logo["source"]).convert("RGBA")
    box = logo.get("tagline_box")
    if box:
        ImageDraw.Draw(img).rectangle(box, fill=(0, 0, 0, 0))
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    out = ASSETS / logo["file"]
    img.save(out, "PNG", optimize=True)
    return out


def dominant_colors(path: Path, n: int = 6) -> list[tuple[str, int]]:
    img = Image.open(path).convert("RGBA")
    img.thumbnail((400, 400))
    pixels = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()
    opaque = [px[:3] for px in pixels if px[3] > 200 and sum(px[:3]) < 690]
    sample = Image.new("RGB", (len(opaque), 1))
    sample.putdata(opaque)
    q = sample.quantize(n)
    pal = q.getpalette()
    return [("#%02X%02X%02X" % tuple(pal[i * 3:i * 3 + 3]), count)
            for count, i in sorted(q.getcolors(), reverse=True)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--colors", action="store_true")
    args = parser.parse_args()
    brand_cfg = json.loads((ASSETS / "brand.json").read_text(encoding="utf-8"))
    print("wrote", make_mark(brand_cfg))
    if args.colors:
        for color, count in dominant_colors(ASSETS / brand_cfg["logo"]["source"]):
            print(color, count)
