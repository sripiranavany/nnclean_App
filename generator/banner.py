"""Template banner generator (Pillow), flyer style. All text is set by Pillow, never by an image model.

feed  1080x1350 (4:5, Facebook / Instagram feed):
    photo panel with a curved edge on the right, logo top left, bold headline with a
    script accent line, ribbon label, short text, round CTA badge on the photo edge,
    "Unsere Leistungen" icon row, benefits card and a contact footer.
story 1080x1920 (WhatsApp Status): photo on top with a curved bottom edge and the
    same blocks stacked below.

The photo comes from photos.py (owner's library, Pexels, optional Gemini image); without
one, the panel gets a 'sparkling clean glass' brand graphic (sparkle_panel).
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ASSETS = Path(__file__).resolve().parent / "assets"
ICONS = ASSETS / "icons"
FORMATS = {"feed": (1080, 1350), "story": (1080, 1920)}
SCALES = (1.0, 0.93, 0.86, 0.8, 0.74, 0.68, 0.62, 0.56)
SS = 3  # supersampling factor for anti-aliased shapes


class BannerError(ValueError):
    pass


# --------------------------------------------------------------------------- primitives

def hex_rgb(value: str, alpha: int | None = None) -> tuple[int, ...]:
    value = value.lstrip("#")
    rgb = tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    return rgb if alpha is None else (*rgb, alpha)


@lru_cache(maxsize=256)
def _font(path: str, size: int, weight: int | None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(path, size)
    if weight is not None:
        try:
            font.set_variation_by_axes([weight])
        except (OSError, ValueError):
            pass  # static font: weight is fixed by the file
    return font


@lru_cache(maxsize=64)
def _icon_mask(name: str) -> Image.Image:
    path = ICONS / f"{name}.png"
    if not path.exists():
        raise BannerError(f"icon {name!r} missing: add it to config/brand and run prepare_icons.py")
    return Image.open(path).convert("L")


def gradient(size: tuple[int, int], c0: tuple[int, ...], c1: tuple[int, ...], angle: float = 0) -> Image.Image:
    """RGBA linear gradient; angle 0 = top->bottom, 90 = left->right."""
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    # A square ramp as large as the diagonal, rotated (CCW) and centre-cropped, always covers
    # the rectangle; autocontrast stretches the visible part back to the full 0..255 range.
    side = math.ceil(math.hypot(w, h)) + 2
    ramp = Image.linear_gradient("L").resize((side, side), Image.Resampling.BILINEAR)
    if angle:
        ramp = ramp.rotate(angle, resample=Image.Resampling.BICUBIC)
    left, top = (side - w) // 2, (side - h) // 2
    ramp = ImageOps.autocontrast(ramp.crop((left, top, left + w, top + h)))
    c0 = c0 if len(c0) == 4 else (*c0, 255)
    c1 = c1 if len(c1) == 4 else (*c1, 255)
    return Image.composite(Image.new("RGBA", (w, h), c1), Image.new("RGBA", (w, h), c0), ramp)


def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if font.getlength(trial) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return [line for line in lines if line]


def cap_height(font: ImageFont.FreeTypeFont) -> float:
    return -font.getbbox("H", anchor="ls")[1]


# --------------------------------------------------------------------------- canvas

class Canvas:
    def __init__(self, size: tuple[int, int], brand: dict):
        self.w, self.h = size
        self.brand = brand
        self.colors = brand["colors"]
        self.img = gradient(size, self.col("background_top"), self.col("background_bottom"))

    def col(self, key: str, alpha: int = 255) -> tuple[int, ...]:
        return hex_rgb(self.colors[key], alpha)

    def font(self, role: str, size: float) -> ImageFont.FreeTypeFont:
        spec = self.brand["fonts"][role]
        return _font(str(ASSETS / spec["file"]), max(8, int(round(size))), spec.get("weight"))

    def fit(self, text: str, role: str, max_w: float, max_lines: int, start: float, minimum: float,
            step: float = 2) -> tuple[ImageFont.FreeTypeFont, list[str]]:
        size = start
        while size >= minimum:
            font = self.font(role, size)
            lines = wrap(text, font, max_w)
            if len(lines) <= max_lines and all(font.getlength(line) <= max_w for line in lines):
                return font, lines
            size -= step
        raise BannerError(f"text does not fit: {text[:60]!r}")

    # -- compositing helpers (all clipped to the canvas)
    def paste(self, layer: Image.Image, origin: tuple[float, float]) -> None:
        x, y = int(round(origin[0])), int(round(origin[1]))
        cx0, cy0 = max(0, -x), max(0, -y)
        cx1, cy1 = min(layer.width, self.w - x), min(layer.height, self.h - y)
        if cx1 > cx0 and cy1 > cy0:
            self.img.alpha_composite(layer.crop((cx0, cy0, cx1, cy1)), dest=(x + cx0, y + cy0))

    def paint(self, mask: Image.Image, origin: tuple[float, float], fill) -> None:
        """Fill `mask` (L) at origin with a colour tuple or an RGBA image of the same size."""
        if isinstance(fill, Image.Image):
            layer = fill.copy()
            layer.putalpha(ImageChops.multiply(fill.getchannel("A"), mask))
        else:
            layer = Image.new("RGBA", mask.size, (*fill[:3], 255))
            alpha = fill[3] if len(fill) == 4 else 255
            layer.putalpha(mask if alpha == 255 else mask.point(lambda v: v * alpha // 255))
        self.paste(layer, origin)

    def mask(self, box, draw_fn, ss: int = SS) -> tuple[Image.Image, tuple[int, int]]:
        """Anti-aliased mask for the region box=(x0, y0, x1, y1). draw_fn(draw, t, s) draws
        with t(x, y) -> supersampled local coordinates and s = scale."""
        x0, y0 = math.floor(box[0]), math.floor(box[1])
        x1, y1 = math.ceil(box[2]), math.ceil(box[3])
        big = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss), 0)

        def t(x: float, y: float) -> tuple[float, float]:
            return (x - x0) * ss, (y - y0) * ss

        draw_fn(ImageDraw.Draw(big), t, ss)
        return big.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS), (x0, y0)

    def shadow(self, mask: Image.Image, origin, blur: int = 18, offset=(0, 10), alpha: int = 70) -> None:
        pad = blur * 2
        soft = ImageOps.expand(mask, border=pad, fill=0).filter(ImageFilter.GaussianBlur(blur))
        self.paint(soft, (origin[0] - pad + offset[0], origin[1] - pad + offset[1]), self.col("navy", alpha))

    def circle(self, cx, cy, r, fill, shadow: bool = False, outline: int = 0) -> None:
        def draw(d, t, s):
            if outline:
                d.ellipse([*t(cx - r, cy - r), *t(cx + r, cy + r)], outline=255, width=outline * s)
            else:
                d.ellipse([*t(cx - r, cy - r), *t(cx + r, cy + r)], fill=255)
        m, o = self.mask((cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2), draw)
        if shadow:
            self.shadow(m, o, blur=14, offset=(0, 8), alpha=60)
        if isinstance(fill, tuple) and len(fill) == 2:  # (top colour, bottom colour) gradient
            fill = gradient(m.size, fill[0], fill[1], angle=20)
        self.paint(m, o, fill)

    def rounded(self, box, radius, fill, shadow: bool = False, border=None) -> None:
        def draw(d, t, s):
            d.rounded_rectangle([*t(box[0], box[1]), *t(box[2], box[3])], radius=radius * s, fill=255)
        m, o = self.mask((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), draw)
        if shadow:
            self.shadow(m, o)
        if border:
            self.paint(m, o, border)
            inner = (box[0] + 2, box[1] + 2, box[2] - 2, box[3] - 2)

            def draw_in(d, t, s):
                d.rounded_rectangle([*t(inner[0], inner[1]), *t(inner[2], inner[3])], radius=(radius - 2) * s,
                                    fill=255)
            m, o = self.mask((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), draw_in)
        self.paint(m, o, fill)

    def icon(self, name: str, cx: float, cy: float, size: float, fill, angle: float = 0) -> None:
        m = _icon_mask(name).resize((max(1, int(size)), max(1, int(size))), Image.Resampling.LANCZOS)
        if angle:
            m = m.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        self.paint(m, (cx - m.width / 2, cy - m.height / 2), fill)

    def text(self, xy, s: str, font, fill, anchor: str = "ls") -> None:
        """Opaque or translucent text, or text filled with a (colour, colour) gradient."""
        left, top, right, bottom = font.getbbox(s, anchor=anchor)
        pad = 4
        m = Image.new("L", (int(right - left) + 2 * pad, int(bottom - top) + 2 * pad), 0)
        ImageDraw.Draw(m).text((pad - left, pad - top), s, font=font, fill=255, anchor=anchor)
        if isinstance(fill, tuple) and len(fill) == 2:
            fill = gradient(m.size, fill[0], fill[1], angle=90)
        self.paint(m, (xy[0] + left - pad, xy[1] + top - pad), fill)

    def lines(self, x, y_top, lines, font, fill, line_h: float, align: str = "left", width: float = 0) -> float:
        """Draw lines starting at y_top (top of capitals); returns the y below the last line."""
        base = y_top + cap_height(font)
        for i, line in enumerate(lines):
            if align == "center":
                self.text((x + width / 2, base + i * line_h), line, font, fill, anchor="ms")
            else:
                self.text((x, base + i * line_h), line, font, fill)
        return base + (len(lines) - 1) * line_h + font.size * 0.28


# --------------------------------------------------------------------------- components

def logo_image(brand: dict) -> Image.Image:
    logo = brand["logo"]
    path = ASSETS / logo["file"]
    if not path.exists():  # logo-mark.png not prepared yet
        path = ASSETS / logo["source"]
    img = Image.open(path).convert("RGBA")
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img


def draw_logo(c: Canvas, x: float, y: float, width: float, on_photo: bool = False) -> None:
    """Original colour logo, no badge. On a photo a thin white outline that follows the
    logo's own strokes keeps it readable on dark or busy photos; the photo shows through."""
    logo = logo_image(c.brand)
    logo = logo.resize((int(width), int(width * logo.height / logo.width)), Image.Resampling.LANCZOS)
    if on_photo:
        pad = 30
        outline = ImageOps.expand(logo.getchannel("A"), border=pad, fill=0)
        outline = outline.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(5))
        c.paint(outline, (x - pad, y - pad), c.col("surface", 215))
    c.paste(logo, (x, y))


def _astroid(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: int) -> None:
    """Four-point star with concave sides, as in the logo."""
    pts = [(cx + r * math.cos(a) ** 3, cy + r * math.sin(a) ** 3)
           for a in (i * 2 * math.pi / 160 for i in range(160))]
    d.polygon(pts, fill=fill)


def sparkle_panel(c: Canvas, size: tuple[int, int], focus: tuple[float, float]) -> Image.Image:
    """Photo-less fallback: deep blue 'freshly cleaned glass' look with soft light bokeh,
    diagonal reflections and brand sparkles. Deterministic, no external assets."""
    import random

    w, h = size
    rng = random.Random(7)
    panel = gradient(size, c.col("accent"), c.col("navy"), angle=35)
    # Radial glow around the focus point.
    glow = Image.new("L", size, 0)
    gd = ImageDraw.Draw(glow)
    fx, fy = focus
    for i in range(12, 0, -1):
        r = max(w, h) * 0.06 * i
        gd.ellipse((fx - r, fy - r, fx + r, fy + r), fill=int(150 * (1 - i / 12) ** 1.6))
    panel.alpha_composite(_tinted(glow.filter(ImageFilter.GaussianBlur(40)), (255, 255, 255)))
    # Soft bokeh circles.
    bokeh = Image.new("L", size, 0)
    bd = ImageDraw.Draw(bokeh)
    for _ in range(26):
        r = rng.uniform(0.02, 0.11) * w
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        bd.ellipse((x - r, y - r, x + r, y + r), fill=rng.randint(25, 70))
    panel.alpha_composite(_tinted(bokeh.filter(ImageFilter.GaussianBlur(6)), (210, 240, 255)))
    # Diagonal glass reflections.
    streaks = Image.new("L", (w * 2, h * 2), 0)
    sd = ImageDraw.Draw(streaks)
    for offset, width, alpha in ((0.30, 0.10, 55), (0.48, 0.03, 70), (0.62, 0.06, 40)):
        x = offset * w * 2
        sd.rectangle((x, 0, x + width * w * 2, h * 2), fill=alpha)
    streaks = streaks.rotate(32, resample=Image.Resampling.BICUBIC).crop((w // 2, h // 2, w // 2 + w, h // 2 + h))
    panel.alpha_composite(_tinted(streaks.filter(ImageFilter.GaussianBlur(10)), (255, 255, 255)))
    # Sparkles (anti-aliased), a big one at the focus and smaller ones around it.
    sp = Image.new("L", (w * 2, h * 2), 0)
    spd = ImageDraw.Draw(sp)
    u = min(w, 600)  # sparkle unit, so wide story panels do not get a giant star
    stars = [(fx, fy, 0.22 * u, 245), (fx + 0.30 * u, fy - 0.24 * u, 0.09 * u, 230),
             (fx - 0.28 * u, fy + 0.24 * u, 0.06 * u, 210)]
    stars += [(rng.uniform(0.05, 0.95) * w, rng.uniform(0.05, 0.95) * h, rng.uniform(0.012, 0.03) * u,
               rng.randint(140, 220)) for _ in range(14)]
    for x, y, r, a in stars:
        _astroid(spd, x * 2, y * 2, r * 2, a)
    sp = sp.resize(size, Image.Resampling.LANCZOS)
    panel.alpha_composite(_tinted(sp.filter(ImageFilter.GaussianBlur(12)), (190, 235, 255)))
    panel.alpha_composite(_tinted(sp, (255, 255, 255)))
    return panel


def _tinted(mask: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    layer = Image.new("RGBA", mask.size, (*rgb, 255))
    layer.putalpha(mask)
    return layer


def draw_photo_panel(c: Canvas, ellipse, photo: Image.Image | None, service_icon: str,
                     icon_center: tuple[float, float]) -> None:
    ex0, ey0, ex1, ey1 = ellipse

    def draw(d, t, s):
        d.ellipse([*t(ex0, ey0), *t(ex1, ey1)], fill=255)
    m, (ox, oy) = c.mask(ellipse, draw, ss=2)
    rx0, ry0, rx1, ry1 = max(0, ox), max(0, oy), min(c.w, ox + m.width), min(c.h, oy + m.height)
    m = m.crop((rx0 - ox, ry0 - oy, rx1 - ox, ry1 - oy))
    size = (rx1 - rx0, ry1 - ry0)

    if photo is not None:
        panel = ImageOps.fit(photo.convert("RGB"), size, Image.Resampling.LANCZOS, centering=(0.5, 0.45))
        panel = ImageEnhance.Color(panel).enhance(1.08)
        panel = ImageEnhance.Contrast(panel).enhance(1.04).convert("RGBA")
        c.paint(m, (rx0, ry0), panel)
    else:
        c.paint(m, (rx0, ry0), sparkle_panel(c, size, (icon_center[0] - rx0, icon_center[1] - ry0)))

    # Double arc along the curved edge (echo of the logo swoosh).
    for grow, width, colour in ((0, 9, c.col("primary")), (22, 4, c.col("accent", 210))):
        box = (ex0 - grow, ey0 - grow, ex1 + grow, ey1 + grow)

        def draw_arc(d, t, s, box=box, width=width):
            d.ellipse([*t(box[0], box[1]), *t(box[2], box[3])], outline=255, width=width * s)
        am, ao = c.mask(box, draw_arc, ss=2)
        c.paint(am, ao, colour)


def draw_decorations(c: Canvas, season: str, spots) -> None:
    spec = c.brand.get("seasons", {}).get(season)
    if not spec:
        return
    light = hex_rgb(spec["color"])
    dark = tuple(int(v * 0.72) for v in light)
    for cx, cy, size, angle, alpha in spots:
        m = _icon_mask(spec["icon"]).resize((int(size), int(size)), Image.Resampling.LANCZOS)
        m = m.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        c.shadow(m, (cx - m.width / 2, cy - m.height / 2), blur=6, offset=(3, 5), alpha=45)
        c.paint(m, (cx - m.width / 2, cy - m.height / 2),
                gradient(m.size, (*light, alpha), (*dark, alpha), angle=35))


def draw_headline(c: Canvas, x, y, width, accent_width, headline, accent, s) -> float:
    hf, hl = c.fit(headline.upper(), "heavy", width, 2, 92 * s, 40)
    y = c.lines(x, y, hl, hf, c.col("navy"), hf.size * 1.06)
    af, al = c.fit(accent, "script", accent_width, 2, 156 * s, 48)
    line_h = af.size * 0.98
    base = y + cap_height(af) * 0.95
    for i, line in enumerate(al):
        c.text((x, base + i * line_h), line, af, (c.col("primary"), c.col("deep")))
    if len(al) == 2:  # thin rule after the first script line, as in a flyer
        start = x + af.getlength(al[0]) + 26
        if accent_width + x - start > 60:
            ry = base - cap_height(af) * 0.32
            c.rounded((start, ry - 1.5, x + accent_width, ry + 1.5), 1.5, c.col("primary"))
    return base + (len(al) - 1) * line_h + af.size * 0.30


def draw_ribbon(c: Canvas, x, y, text, max_w, s) -> float:
    f, _ = c.fit(text.upper(), "bold", max_w - 52 * s, 1, 31 * s, 16, step=1)
    h = f.size * 2.15
    w = f.getlength(text.upper()) + 52 * s
    c.rounded((x, y, x + w, y + h), 4, c.col("navy"))
    c.text((x + w / 2, y + h / 2), text.upper(), f, c.col("text_light"), anchor="mm")
    return y + h


def draw_paragraph(c: Canvas, x, y, text, width, size, max_lines) -> float:
    f, lines = c.fit(text, "body", width, max_lines, size, size * 0.72, step=1)
    return c.lines(x, y, lines, f, c.col("text_dark"), f.size * 1.48)


def draw_cta_badge(c: Canvas, cx, cy, r, text) -> None:
    c.circle(cx, cy, r, (c.col("deep"), c.col("navy")), shadow=True)
    ring = r * 0.87

    def dashes(d, t, s):
        for i in range(40):
            a0 = i * 9
            d.arc([*t(cx - ring, cy - ring), *t(cx + ring, cy + ring)], a0, a0 + 5, fill=255, width=3 * s)
    m, o = c.mask((cx - r, cy - r, cx + r, cy + r), dashes)
    c.paint(m, o, c.col("surface", 200))
    rows = [line.upper() for line in text.split("\n") if line.strip()]
    f = c.font("heavy", r * 0.25)
    while max(f.getlength(row) for row in rows) > r * 1.45 and f.size > 12:
        f = c.font("heavy", f.size - 1)
    line_h = f.size * 1.14
    icon = r * 0.26
    block = len(rows) * line_h + icon * 0.9
    top = cy - block / 2
    for i, row in enumerate(rows):
        c.text((cx, top + cap_height(f) + i * line_h), row, f, c.col("text_light"), anchor="ms")
    c.icon("event_available", cx, top + len(rows) * line_h + icon * 0.55, icon, c.col("text_light", 230))


def draw_features(c: Canvas, x, y, width, title, items, d, title_size) -> float:
    hf = c.font("bold", title_size * 1.4)
    label = title.upper()
    tw = hf.getlength(label)
    mid = x + width / 2
    base = y + cap_height(hf)
    c.text((mid, base), label, hf, c.col("primary"), anchor="ms")
    ly = base - cap_height(hf) / 2
    for a, b in ((x, mid - tw / 2 - 20), (mid + tw / 2 + 20, x + width)):
        if b - a > 10:
            c.rounded((a, ly - 1.5, b, ly + 1.5), 1.5, c.col("primary", 170))
    top = base + title_size * 1.5
    col = width / max(1, len(items))
    bottom = top
    for i, item in enumerate(items):
        cx = x + col * (i + 0.5)
        cy = top + d / 2
        c.circle(cx, cy, d / 2, (c.col("accent"), c.col("primary_dark")), shadow=True)
        c.circle(cx, cy, d / 2 - 5, c.col("surface", 120), outline=2)
        c.icon(item["icon"], cx, cy, d * 0.5, c.col("text_light"))
        rows = [r.upper() for r in item["title"].split("\n")]
        tf = c.font("heavy", title_size)
        while max(tf.getlength(r) for r in rows) > col - 10 and tf.size > 10:
            tf = c.font("heavy", tf.size - 1)
        ty = c.lines(cx - col / 2, cy + d / 2 + title_size * 0.9, rows, tf, c.col("navy"), tf.size * 1.2,
                     align="center", width=col)
        if item.get("sub"):
            sf, sl = c.fit(item["sub"].upper(), "body", col - 8, 2, title_size * 0.76, 9, step=1)
            ty = c.lines(cx - col / 2, ty + title_size * 0.2, sl, sf, c.col("text_muted"), sf.size * 1.25,
                         align="center", width=col)
        bottom = max(bottom, ty)
    return bottom


def draw_benefits_card(c: Canvas, box, title, highlights, s=1.0) -> None:
    x0, y0, x1, y1 = box
    c.rounded(box, 26, c.col("surface"), shadow=True, border=c.col("line"))
    pad = 26
    tf = c.font("script", 44 * s)
    base = y0 + pad + cap_height(tf)
    c.text((x0 + pad, base), title, tf, (c.col("primary"), c.col("deep")))
    top = base + 20
    n = max(1, len(highlights))
    row_h = (y1 - pad * 0.6 - top) / n
    d = min(42 * s, row_h * 0.8)
    text_w = x1 - pad * 0.7 - (x0 + pad + d + 14)
    # One shared size for all rows, single line if possible (2 lines only when the row has room).
    for size in range(int(20 * s), 11, -1):
        f = c.font("body", size)
        if all(f.getlength(h["text"]) <= text_w for h in highlights):
            layouts = [[h["text"]] for h in highlights]
            break
        if row_h >= size * 2.6 and all(len(wrap(h["text"], f, text_w)) <= 2 for h in highlights):
            layouts = [wrap(h["text"], f, text_w) for h in highlights]
            break
    else:
        raise BannerError("highlights do not fit the card")
    for i, (item, lines) in enumerate(zip(highlights, layouts)):
        cy = top + row_h * (i + 0.5)
        cx = x0 + pad + d / 2
        c.circle(cx, cy, d / 2, c.col("tint"))
        c.icon(item["icon"], cx, cy, d * 0.58, c.col("primary"))
        lh = f.size * 1.2
        block = (len(lines) - 1) * lh + cap_height(f)
        c.lines(cx + d / 2 + 14, cy - block / 2, lines, f, c.col("text_dark"), lh)


def draw_highlight_grid(c: Canvas, x, y, width, highlights, size) -> float:
    cols = 2
    col_w = width / cols
    d = size * 1.9
    bottom = y
    for i, item in enumerate(highlights):
        cx = x + col_w * (i % cols) + d / 2
        cy = y + (i // cols) * d * 1.35 + d / 2
        c.circle(cx, cy, d / 2, c.col("tint"))
        c.icon(item["icon"], cx, cy, d * 0.58, c.col("primary"))
        tx = cx + d / 2 + 16
        f, lines = c.fit(item["text"], "semibold", col_w - d - 30, 2, size, size * 0.65, step=1)
        lh = f.size * 1.2
        block = (len(lines) - 1) * lh + cap_height(f)
        c.lines(tx, cy - block / 2, lines, f, c.col("text_dark"), lh)
        bottom = cy + d / 2
    return bottom


def draw_footer(c: Canvas, y0, y1, cy, contact: dict, copy: dict, s=1.0) -> None:
    c.paste(gradient((c.w, y1 - y0), c.col("navy"), c.col("primary_dark"), angle=90), (0, y0))
    # Phone emblem + call to action.
    ex, r = 64 * s + 40, 44 * s
    c.circle(ex, cy, r, c.col("text_light"), outline=3)
    c.icon("call", ex, cy, r * 1.05, c.col("text_light"))
    tx = ex + r + 26 * s
    divider = c.w * 0.535
    tf, _ = c.fit(copy["contact_title"].upper(), "heavy", divider - tx - 24, 1, 27 * s, 14, step=1)
    c.text((tx, cy - 6 * s), copy["contact_title"].upper(), tf, c.col("text_light"))
    sf, _ = c.fit(copy["contact_sub"], "script", divider - tx - 24, 1, 30 * s, 14, step=1)
    c.text((tx, cy + 34 * s), copy["contact_sub"], sf, c.col("text_light", 235))
    c.rounded((divider - 1, cy - 58 * s, divider + 1, cy + 58 * s), 1, c.col("text_light", 120))
    rows = [("call", contact["phone"])]
    if contact.get("whatsapp"):
        rows.append(("chat", contact["whatsapp"]))
    rows += [("mail", contact["email"]), ("language", contact["website"])]
    row_h = min(40 * s, (y1 - y0 - 30) / len(rows))
    rf, _ = c.fit(max((r[1] for r in rows), key=len), "semibold", c.w - divider - 110 * s, 1, 23 * s, 12,
                  step=1)
    top = cy - row_h * (len(rows) - 1) / 2
    for i, (icon, value) in enumerate(rows):
        ry = top + i * row_h
        c.icon(icon, divider + 46 * s, ry, 26 * s, c.col("text_light"))
        c.text((divider + 74 * s, ry), value, rf, c.col("text_light"), anchor="lm")


# --------------------------------------------------------------------------- layouts

def _ellipse_x_at(ellipse, y) -> float:
    """Left edge x of the ellipse at height y."""
    ex0, ey0, ex1, ey1 = ellipse
    cx, cy, rx, ry = (ex0 + ex1) / 2, (ey0 + ey1) / 2, (ex1 - ex0) / 2, (ey1 - ey0) / 2
    k = max(0.0, 1 - ((y - cy) / ry) ** 2)
    return cx - rx * math.sqrt(k)


def _ellipse_y_at(ellipse, x) -> float:
    """Bottom edge y of the ellipse at x."""
    ex0, ey0, ex1, ey1 = ellipse
    cx, cy, rx, ry = (ex0 + ex1) / 2, (ey0 + ey1) / 2, (ex1 - ex0) / 2, (ey1 - ey0) / 2
    k = max(0.0, 1 - ((x - cx) / rx) ** 2)
    return cy + ry * math.sqrt(k)


def _try_scales(base: Canvas, draw_stack, limit: float, scales=SCALES) -> tuple[Canvas, float, float]:
    """Render the text stack at decreasing scales until it ends above `limit`.
    Returns (canvas, scale, end_y)."""
    for s in scales:
        trial = Canvas.__new__(Canvas)
        trial.__dict__.update(base.__dict__)
        trial.img = base.img.copy()
        try:
            end = draw_stack(trial, s)
        except BannerError:
            continue
        if end <= limit:
            return trial, s, end
    raise BannerError("banner text is too long for the layout; shorten headline/subline")


def render_feed(post: dict, info: dict, brand: dict, config: dict, photo) -> Image.Image:
    c = Canvas(FORMATS["feed"], brand)
    copy, contact = config["banner_copy"], config["business"]
    ellipse = (520, -260, 1500, 880)
    draw_photo_panel(c, ellipse, photo, info["service_icon"], (835, 390))
    draw_decorations(c, info["season"], [(476, 262, 104, -24, 235), (918, 842, 84, 28, 240)])
    draw_logo(c, 46, 34, 250)

    x = 58

    def stack(t: Canvas, s: float) -> float:
        # The photo edge is at x~520 here, so the column stays left of it.
        y = draw_headline(t, x, 312 + 18 * s, 448, 462, post["headline"], post["headline_accent"], s)
        y = draw_ribbon(t, x, y + 20 * s, post["ribbon"], 470, s)
        # Body text shrinks less than the headline so it stays readable.
        return draw_paragraph(t, x, y + 34 * s, post["subline"], 470, 27 * min(1.0, s + 0.12), 4)

    c, _, _ = _try_scales(c, stack, 878)
    by = 745
    draw_cta_badge(c, _ellipse_x_at(ellipse, by) + 12, by, 104, copy["cta_badge"])
    features = info.get("features") or []
    if features:
        draw_features(c, x - 6, 902, 610, copy["features_title"], features[:4], 90, 17)
    draw_benefits_card(c, (692, 884, 1042, 1166), info["card_title"], post["highlights"])
    draw_footer(c, 1188, 1350, 1268, contact, copy)
    draw_decorations(c, info["season"], [(1040, 1200, 120, 16, 230)])
    return c.img.convert("RGB")


def render_story(post: dict, info: dict, brand: dict, config: dict, photo) -> Image.Image:
    c = Canvas(FORMATS["story"], brand)
    copy, contact = config["banner_copy"], config["business"]
    ellipse = (-420, -760, 1500, 820)
    draw_photo_panel(c, ellipse, photo, info["service_icon"], (640, 470))
    draw_decorations(c, info["season"], [(990, 250, 120, 18, 235), (70, 760, 92, -22, 240)])
    draw_logo(c, 80, 200, 250, on_photo=True)
    bx = 862
    by = _ellipse_y_at(ellipse, bx)
    draw_cta_badge(c, bx, by, 124, copy["cta_badge"])

    x, width = 72, 936
    footer_top = 1690

    limit = footer_top - 50

    def stack(t: Canvas, s: float, with_grid: bool = True, extra: float = 0) -> float:
        y = draw_headline(t, x, by + 135, width - 140, width, post["headline"], post["headline_accent"], s)
        y = draw_ribbon(t, x, y + 22 * s + extra, post["ribbon"], width, s)
        y = draw_paragraph(t, x, y + 38 * s + extra, post["subline"], width, 30 * s, 4)
        if with_grid and post["highlights"]:
            y = draw_highlight_grid(t, x, y + 44 * s + extra, width, post["highlights"][:4], 25 * s)
        return y

    base = c
    scales = (1.3, 1.22, 1.15, 1.08) + SCALES
    with_grid = True
    try:
        c, s, end = _try_scales(base, stack, limit, scales)
    except BannerError:
        with_grid = False
        c, s, end = _try_scales(base, lambda t, s: stack(t, s, with_grid=False), limit, scales)
    slack = limit - end
    if slack > 30:  # spread leftover space between the blocks instead of one gap above the footer
        extra = min(70.0, slack / 4)
        c, _, _ = _try_scales(base, lambda t, _s: stack(t, s, with_grid, extra), limit, (s,))
    draw_footer(c, footer_top, 1920, footer_top + 96, contact, copy, s=1.05)
    draw_decorations(c, info["season"], [(1030, footer_top + 6, 130, 16, 230)])
    return c.img.convert("RGB")


# --------------------------------------------------------------------------- greeting layout

def _full_photo(c: Canvas, photo: Image.Image | None, centering=(0.5, 0.42)) -> None:
    """Photo over the whole banner; without one, a brand gradient with the sparkle graphic."""
    if photo is not None:
        bg = ImageOps.fit(photo.convert("RGB"), (c.w, c.h), Image.Resampling.LANCZOS, centering=centering)
        bg = ImageEnhance.Color(bg).enhance(1.06)
        c.paste(bg.convert("RGBA"), (0, 0))
    else:
        c.paste(gradient((c.w, c.h), c.col("primary"), c.col("navy"), angle=90), (0, 0))
        c.paste(sparkle_panel(c, (c.w, c.h), (c.w * 0.72, c.h * 0.22)), (0, 0))


def _shade(c: Canvas, y0: float, y1: float, alpha: int) -> None:
    """Navy veil fading in from y0 to y1 and solid below, so white text stays readable on any photo."""
    y0, y1 = int(y0), int(y1)
    ramp = Image.linear_gradient("L").resize((c.w, max(1, y1 - y0)))
    veil = Image.new("RGBA", (c.w, c.h - y0), c.col("navy"))
    a = Image.new("L", veil.size, alpha)
    a.paste(ramp.point(lambda v: v * alpha // 255), (0, 0))
    veil.putalpha(a)
    c.paste(veil, (0, y0))


def draw_greeting_text(c: Canvas, x, y, width, post: dict, signature: str, s: float) -> float:
    """Centred greeting: bold first words, large script continuation, divider, wish, signature."""
    white = c.col("text_light")
    hf, hl = c.fit(post["headline"].upper(), "heavy", width, 2, 78 * s, 34)
    y = c.lines(x, y, hl, hf, white, hf.size * 1.06, align="center", width=width)
    af, al = c.fit(post["headline_accent"], "script", width, 2, 150 * s, 50)
    line_h = af.size * 0.98
    base = y + cap_height(af) * 0.95
    for i, line in enumerate(al):
        c.text((x + width / 2, base + i * line_h), line, af, (white, c.col("tint")), anchor="ms")
    y = base + (len(al) - 1) * line_h + af.size * 0.34
    cx = x + width / 2
    c.rounded((cx - 150 * s, y, cx - 26 * s, y + 3), 1.5, c.col("accent"))
    c.rounded((cx + 26 * s, y, cx + 150 * s, y + 3), 1.5, c.col("accent"))
    c.circle(cx, y + 1.5, 7 * s, c.col("accent"))
    bf, bl = c.fit(post["subline"], "body", width * 0.9, 4, 30 * s, 20, step=1)
    y = c.lines(x + width * 0.05, y + 34 * s, bl, bf, c.col("text_light", 240), bf.size * 1.45,
                align="center", width=width * 0.9)
    if signature:
        sf = c.font("script", 48 * s)
        y += 30 * s + cap_height(sf)
        c.text((cx, y), signature, sf, c.col("text_light"), anchor="ms")
        y += sf.size * 0.3
    return y


def _greeting(c: Canvas, post: dict, config: dict, photo, *, logo_xy, logo_w, text_top, footer: tuple,
              shade_from: float, scales=SCALES) -> Image.Image:
    gcfg = config.get("greetings", {})
    copy = {**config["banner_copy"], **gcfg.get("footer_copy", {})}
    footer_top, footer_cy, fs = footer
    _full_photo(c, photo)
    _shade(c, shade_from, text_top + 40, 215)
    draw_logo(c, *logo_xy, logo_w, on_photo=True)
    x, width, limit = 70, c.w - 140, footer_top - 46

    def stack(t: Canvas, s: float, top: float = text_top) -> float:
        return draw_greeting_text(t, x, top, width, post, gcfg.get("signature", ""), s)

    base = c
    _, s, end = _try_scales(base, stack, limit, scales)
    top = text_top + (limit - end)  # sit just above the footer, so the photo shows as much as possible
    c, _, _ = _try_scales(base, lambda t, _s: stack(t, s, top), limit + 1, (s,))
    draw_footer(c, footer_top, c.h, footer_cy, config["business"], copy, s=fs)
    return c.img.convert("RGB")


def render_greeting_feed(post: dict, info: dict, brand: dict, config: dict, photo) -> Image.Image:
    return _greeting(Canvas(FORMATS["feed"], brand), post, config, photo, logo_xy=(46, 34), logo_w=250,
                     text_top=560, footer=(1188, 1268, 1.0), shade_from=420)


def render_greeting_story(post: dict, info: dict, brand: dict, config: dict, photo) -> Image.Image:
    # Top ~200 px stay clear of text: WhatsApp shows the sender's name there.
    return _greeting(Canvas(FORMATS["story"], brand), post, config, photo, logo_xy=(80, 200), logo_w=250,
                     text_top=900, footer=(1690, 1786, 1.05), shade_from=720, scales=(1.15, 1.08) + SCALES)


RENDERERS = {"feed": render_feed, "story": render_story}
GREETING_RENDERERS = {"feed": render_greeting_feed, "story": render_greeting_story}


def render(post: dict, info: dict, brand: dict, config: dict, fmt: str = "feed",
           photo: Image.Image | None = None) -> Image.Image:
    """post: validated text (headline, headline_accent, ribbon, subline, highlights).
    info: context dict (season, service_icon, features, card_title)."""
    renderers = GREETING_RENDERERS if info.get("kind") == "greeting" else RENDERERS
    if fmt not in renderers:
        raise BannerError(f"unknown format {fmt!r}")
    return renderers[fmt](post, info, brand, config, photo)


def render_all(post: dict, info: dict, brand: dict, config: dict, out_dir: Path,
               photo: Image.Image | None = None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for fmt in RENDERERS:
        # Baseline JPEG: Instagram only accepts JPEG (no progressive/MPO); Facebook max 4 MB.
        path = out_dir / f"{fmt}.jpg"
        render(post, info, brand, config, fmt, photo).save(path, "JPEG", quality=92, optimize=True,
                                                           progressive=False, subsampling=0)
        paths[fmt] = path
    return paths
