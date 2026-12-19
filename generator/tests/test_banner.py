import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import banner
from context import build_context, load_calendar, load_config
from store import content_hash
from prompt import fallback_post
from validate import validate_post

BRAND = json.loads((banner.ASSETS / "brand.json").read_text(encoding="utf-8"))
CONFIG = load_config()
SIZES = {"feed": (1080, 1350), "story": (1080, 1920)}
LONG = {
    "headline": "Richtig entsorgen heute",                    # 23 of 24 chars
    "headline_accent": "und fachgerecht recyceln!",          # 25 of 26
    "ribbon": "Professionelle Demontage & Räumung",          # 34 of 34
    "subline": ("Alte Möbel, volle Keller und Estriche: Wir demontieren, räumen und entsorgen alles "
                "fachgerecht. Wiederverwertbares geht ins Recycling, schnell und sauber."),  # ~160
    "highlights": [{"icon": "handyman", "text": "Demontage ganz inklusive"},
                   {"icon": "recycling", "text": "Fachgerechtes Recycling"},
                   {"icon": "task_alt", "text": "Alles aus einer Hand für"},
                   {"icon": "location_on", "text": "In der ganzen Region Bern"}],
}


def info_for(day):
    return build_context(day, CONFIG, load_calendar(), [], offline=True).to_dict()


class BannerTest(unittest.TestCase):
    def test_sizes_with_and_without_photo(self):
        info = info_for(dt.date(2026, 12, 19))
        post = validate_post(fallback_post(build_context(dt.date(2026, 12, 19), CONFIG, load_calendar(), [],
                                                         offline=True)), CONFIG).post
        photo = Image.new("RGB", (1200, 1600), (200, 180, 160))
        for fmt, size in SIZES.items():
            for bg in (None, photo):
                img = banner.render(post, info, BRAND, CONFIG, fmt, bg)
                self.assertEqual(img.size, size)
                self.assertEqual(img.mode, "RGB")

    def test_longest_allowed_text_fits(self):
        lim = CONFIG["limits"]
        self.assertLessEqual(len(LONG["headline"]), lim["headline_max_chars"])
        self.assertLessEqual(len(LONG["headline_accent"]), lim["accent_max_chars"])
        self.assertLessEqual(len(LONG["ribbon"]), lim["ribbon_max_chars"])
        self.assertLessEqual(len(LONG["subline"]), lim["subline_max_chars"])
        self.assertTrue(all(len(h["text"]) <= lim["highlight_max_chars"] for h in LONG["highlights"]))
        info = info_for(dt.date(2027, 10, 1))
        for fmt in SIZES:
            banner.render(LONG, info, BRAND, CONFIG, fmt)

    def test_fallback_renders_all_year(self):
        for month in range(1, 13):
            day = dt.date(2027, month, 10)
            ctx = build_context(day, CONFIG, load_calendar(), [], offline=True)
            post = validate_post(fallback_post(ctx), CONFIG).post
            banner.render(post, ctx.to_dict(), BRAND, CONFIG, "feed")

    def test_all_configured_icons_exist(self):
        names = set(CONFIG["highlight_icons"]) | {s["icon"] for s in BRAND["seasons"].values()}
        for service in CONFIG["services"].values():
            names |= {f["icon"] for f in service["features"]} | {h["icon"] for h in service["highlights"]}
            names.add(service["icon"])
        for name in names:
            self.assertTrue((banner.ICONS / f"{name}.png").exists(), name)

    def test_render_all_and_hash(self):
        info = info_for(dt.date(2026, 12, 19))
        with tempfile.TemporaryDirectory() as tmp:
            paths = banner.render_all(LONG, info, BRAND, CONFIG, Path(tmp))
            self.assertEqual(set(paths), {"feed", "story"})
            h1 = content_hash("Text", paths)
            self.assertEqual(h1, content_hash("Text", paths))
            self.assertNotEqual(h1, content_hash("Text!", paths))


if __name__ == "__main__":
    unittest.main()
