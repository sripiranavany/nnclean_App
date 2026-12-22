"""Background photo for the banner, tried in this order:

1. library  - the owner's own photos: assets/photos/<topic_id>/, assets/photos/<service>/,
              assets/photos/common/ (most authentic). The repo is public: never add photos
              showing customers, addresses or other private details.
2. pexels   - real stock photos from the free Pexels API (PEXELS_API_KEY, Authorization header).
              (Pexels paused new API keys in Dec 2026; kept for when a key is available.)
3. pixabay  - real stock photos from the free Pixabay API (PIXABAY_API_KEY). Pixabay only accepts
              the key as a URL query parameter, so request URLs are never logged and errors are
              reported by type only. Images are downloaded (no hotlinking), max 1280 px.
4. gemini   - photorealistic AI background from a Gemini image model (GEMINI_API_KEY).
              NOT on the free tier (about USD 0.04 per image), so off unless
              config.json photos.gemini_image.enabled is true. The prompt is built only from
              our own calendar data and always asks for an image without any text.

Every result carries a credit/source entry for the post JSON.
"""

from __future__ import annotations

import base64
import io
import logging
import os
import random
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image

from context import clean_external_text

LIBRARY = Path(__file__).resolve().parent / "assets" / "photos"
PEXELS_URL = "https://api.pexels.com/v1/search"
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
PIXABAY_URL = "https://pixabay.com/api/"
ALLOWED_HOSTS = {"images.pexels.com"}
PIXABAY_HOSTS = {"pixabay.com", "cdn.pixabay.com"}
MAX_BYTES = 15 * 1024 * 1024
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")  # decoded content must be one of these, whatever the name
SEASON_EN = {"Winter": "winter", "Frühling": "spring", "Sommer": "summer", "Herbst": "autumn"}
log = logging.getLogger(__name__)


@dataclass
class Photo:
    image: Image.Image
    credit: dict


def _decode(data: bytes) -> Image.Image:
    if len(data) > MAX_BYTES:
        raise ValueError("image too large")
    Image.MAX_IMAGE_PIXELS = 40_000_000
    # Only the formats photo sources deliver: Pillow then never runs its parsers for rarer formats
    # (TIFF, BMP, PDF, ...), where most of its security bugs have been found.
    image = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS)
    image.load()
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        alpha = image.convert("RGBA").getchannel("A")
        if alpha.getextrema()[0] < 250:  # transparent areas: a cut-out, its hidden colours show as stripes
            raise ValueError("image has a transparent background")
    return image.convert("RGB")


# --------------------------------------------------------------------------- 1. owner's library

def pick_local(topic_id: str, service: str, seed: int, library: Path = LIBRARY) -> Photo | None:
    for folder in (library / topic_id, library / service, library / "common"):
        if folder.is_dir():
            files = sorted(p for p in folder.iterdir() if p.suffix.lower() in PHOTO_TYPES)
            if files:
                path = random.Random(seed).choice(files)
                try:
                    return Photo(_decode(path.read_bytes()), {"source": "library", "file": path.name})
                except (OSError, ValueError) as exc:  # wrong format, damaged or too large
                    log.warning("library photo %s skipped: %s", path.name, type(exc).__name__)
                    return None
    return None


# --------------------------------------------------------------------------- 2. Pexels (free)

def fetch_pexels(query: str, seed: int, api_key: str | None = None, timeout: float = 20) -> Photo | None:
    api_key = api_key or os.environ.get("PEXELS_API_KEY")
    if not api_key or not query:
        return None
    try:
        resp = requests.get(PEXELS_URL, headers={"Authorization": api_key}, timeout=timeout,
                            params={"query": query, "orientation": "portrait", "per_page": 15})
        resp.raise_for_status()
        photos = resp.json().get("photos") or []
        if not photos:
            return None
        item = random.Random(seed).choice(photos)
        url = item["src"]["large2x"]
        if urlparse(url).scheme != "https" or urlparse(url).hostname not in ALLOWED_HOSTS:
            raise ValueError("unexpected image host")
        img_resp = requests.get(url, timeout=timeout, stream=True)
        img_resp.raise_for_status()
        image = _decode(img_resp.raw.read(MAX_BYTES + 1, decode_content=True))
        return Photo(image, {
            "source": "Pexels",
            "photographer": clean_external_text(item.get("photographer", ""), 80),
            "url": clean_external_text(item.get("url", ""), 200),
        })
    except (requests.RequestException, ValueError, KeyError, OSError) as exc:
        log.warning("Pexels photo unavailable: %s", type(exc).__name__)
        return None


# --------------------------------------------------------------------------- 3. Pixabay (free)

# Tags that mean the photo is not a usable interior/cleaning scene, or shows people
# (Pixabay's licence warns about recognisable people in commercial use).
BAD_TAGS = {"texture", "paper", "pattern", "wallpaper", "abstract", "church", "cathedral", "dom", "temple",
            "mosque", "religion", "people", "person", "woman", "man", "girl", "boy", "child", "children",
            "kid", "baby", "portrait", "face", "model", "couple", "family", "selfie", "food", "car",
            "illustration", "drawing", "painting", "clutter", "mess", "messy", "dirty", "ruin", "abandoned",
            "skyscraper", "high-rise", "rappelling", "abseiling", "climber", "worker", "workers"}
GOOD_TAGS = {"room", "interior", "home", "house", "apartment", "flat", "living", "kitchen", "bathroom",
             "bedroom", "window", "windows", "clean", "cleaning", "furniture", "sofa", "couch", "moving",
             "box", "boxes", "cardboard", "recycling", "office", "hallway", "entrance", "door", "garage",
             "basement", "storage", "shelf", "shelves", "tools", "broom", "mop", "bucket", "gloves",
             "decoration", "table", "bright", "modern", "minimalist", "design", "architecture"}


def _tags(hit: dict) -> set[str]:
    words: set[str] = set()
    for tag in str(hit.get("tags", "")).lower().split(","):
        words |= set(tag.split())
    return words


def score_hit(hit: dict, query: str) -> float:
    """Higher is better; negative means unusable."""
    tags = _tags(hit)
    if tags & BAD_TAGS:
        return -1
    if urlparse(str(hit.get("largeImageURL", ""))).path.lower().endswith(".png"):
        return -1  # Pixabay serves cut-outs with a transparent background as PNG: no use as a background
    q = set(query.lower().split())
    return 3 * len(tags & q) + len(tags & GOOD_TAGS) + min(hit.get("likes", 0), 500) / 500


def _pixabay_search(api_key: str, q: str, timeout: float) -> list[dict]:
    # Key must be a query parameter here; never log this request or its URL.
    resp = requests.get(PIXABAY_URL, timeout=timeout, params={
        "key": api_key, "q": q[:100], "image_type": "photo", "orientation": "vertical",
        "safesearch": "true", "min_width": 800, "per_page": 30, "order": "popular"})
    if resp.status_code != 200:
        raise ValueError(f"HTTP {resp.status_code}")
    return [h for h in resp.json().get("hits", []) if h.get("largeImageURL")]


def fetch_pixabay(queries: list[str] | str, seed: int, api_key: str | None = None,
                  exclude: set[str] | frozenset = frozenset(), timeout: float = 20) -> Photo | None:
    """Search the queries in order; keep hits with fitting tags, skip recently used photos,
    then pick (seeded) among the best five."""
    api_key = api_key or os.environ.get("PIXABAY_API_KEY")
    queries = [queries] if isinstance(queries, str) else [q for q in queries if q]
    if not api_key or not queries:
        return None
    try:
        scored: dict[int, tuple[float, dict]] = {}
        for query in queries:
            words = query.split()
            # Pixabay ANDs all words, so fall back to shorter queries when a long one finds nothing.
            for n in sorted({len(words), min(len(words), 2)}, reverse=True):
                q = " ".join(words[:n])
                hits = _pixabay_search(api_key, q, timeout)
                good = 0
                for h in hits:
                    sc = score_hit(h, q)
                    if sc < 0 or h.get("pageURL") in exclude:
                        continue
                    good += 1
                    if sc > scored.get(h.get("id"), (-1, None))[0]:
                        scored[h.get("id")] = (sc, h)
                log.info("Pixabay: %d results, %d usable for %r", len(hits), good, q)
                if good:
                    break
            if len(scored) >= 5:
                break
        if not scored:
            log.info("Pixabay: nothing usable for %r", queries)
            return None
        best = sorted(scored.values(), key=lambda t: t[0], reverse=True)[:5]
        item = random.Random(seed).choice(best)[1]
        url = item["largeImageURL"]
        if urlparse(url).scheme != "https" or urlparse(url).hostname not in PIXABAY_HOSTS:
            raise ValueError("unexpected image host")
        img_resp = requests.get(url, timeout=timeout, stream=True)
        img_resp.raise_for_status()
        image = _decode(img_resp.raw.read(MAX_BYTES + 1, decode_content=True))
        return Photo(image, {
            "source": "Pixabay",
            "photographer": clean_external_text(item.get("user", ""), 80),
            "url": clean_external_text(item.get("pageURL", ""), 200),
            "tags": clean_external_text(item.get("tags", ""), 120),
        })
    except (requests.RequestException, ValueError, KeyError, OSError) as exc:
        # str(exc) of a requests error can contain the URL (with the key): log the type only.
        # Our ValueError messages never contain the URL.
        detail = str(exc)[:80] if isinstance(exc, ValueError) else type(exc).__name__
        log.warning("Pixabay photo unavailable: %s", detail)
        return None


# --------------------------------------------------------------------------- 4. Gemini image (paid)

def image_prompt(scene: str, season: str) -> str:
    """Prompt from trusted calendar data only. No text in the image: Pillow sets all text."""
    return (
        f"Photorealistic photograph: {scene}. Setting: a modern, bright Swiss home, "
        f"{SEASON_EN.get(season, '')} season, natural daylight. Style: high-end interior / lifestyle "
        "photography, sharp focus, natural colours, clean and inviting, plenty of calm space. "
        "Strictly no text, letters, numbers, signs, logos, brand names or watermarks. "
        "No recognisable faces; hands or people seen from behind are fine."
    )


def fetch_gemini_image(scene: str, season: str, settings: dict, api_key: str | None = None,
                       timeout: float = 120) -> Photo | None:
    api_key = api_key or os.environ.get("GEMINI_API_KEY")
    if not api_key or not scene:
        return None
    body = {
        "model": settings["model"],
        "input": image_prompt(scene, season),
        "response_format": {"type": "image", "mime_type": "image/jpeg",
                            "aspect_ratio": settings.get("aspect_ratio", "3:4"),
                            "image_size": settings.get("image_size", "2K")},
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json",
               "Api-Revision": settings.get("api_revision", "2026-05-20")}
    try:
        resp = requests.post(GEMINI_INTERACTIONS_URL, headers=headers, json=body, timeout=timeout)
        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        data = None
        for step in resp.json().get("steps", []):
            if step.get("type") != "model_output":
                continue
            for block in step.get("content", []):
                if block.get("type") == "image" and block.get("data"):
                    data = block["data"]  # keep the last image block
        if not data:
            raise ValueError("no image in response")
        image = _decode(base64.b64decode(data))
        return Photo(image, {"source": "Gemini (AI generated)", "model": settings["model"]})
    except (requests.RequestException, ValueError, KeyError, OSError) as exc:
        log.warning("Gemini image unavailable: %s", str(exc)[:200])
        return None


# --------------------------------------------------------------------------- chain

def find_photo(ctx: dict, config: dict, seed: int, online: bool = True,
               exclude: set[str] | frozenset = frozenset()) -> Photo | None:
    """ctx: PostContext.to_dict(). Tries library, Pexels, Pixabay, then Gemini (if enabled).
    exclude: photo page URLs used in recent posts."""
    photo = pick_local(ctx["topic_id"], ctx["service"], seed)
    if photo or not online:
        return photo
    queries = ctx.get("photo_queries") or [ctx["photo_query"]]
    photo = fetch_pexels(queries[0], seed) or fetch_pixabay(queries, seed, exclude=exclude)
    if photo:
        return photo
    gem = config.get("photos", {}).get("gemini_image", {})
    if gem.get("enabled"):
        return fetch_gemini_image(ctx.get("image_scene") or ctx["photo_query"], ctx["season"], gem)
    return None
