"""Generate one weekly post: context -> text (Gemini or fallback) -> photo -> banners -> post.json.

    python generate.py --offline                    # no network, fallback text, brand panel
    python generate.py                              # uses GEMINI_API_KEY / PIXABAY_API_KEY if set
    python generate.py --date 2027-03-15 --record   # record in history.json (used by the weekly workflow)
    python generate.py --stage                      # also stage for approval: pending/<id>.json + docs/posts/<id>/

Without --stage everything stays in out/<date>/ (git-ignored).
The functions here are reused by review.py (regenerate / edit from the app).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path

from PIL import Image

import banner
from context import (BASE_DIR, PostContext, append_history, build_context, load_calendar, load_config,
                     load_history, load_json)
from gemini import GeminiError, api_key_from_env, write_post
from photos import find_photo
from prompt import fallback_post
from store import Store, StoreError, content_hash
from validate import final_caption, validate_post

log = logging.getLogger("generate")
BANNER_KEYS = ("headline", "headline_accent", "ribbon", "subline", "highlights")


def write_text(ctx: PostContext, config: dict, offline: bool) -> tuple[dict, str, str | None]:
    """Validated post text from Gemini, or the calendar fallback. Returns (post, source, model)."""
    api_key = None if offline else api_key_from_env()
    if api_key:
        try:
            return write_post(ctx, config, api_key).post, "gemini", config["gemini"]["model"]
        except GeminiError as exc:
            log.warning("Gemini failed, using fallback text: %s", exc)
    elif not offline:
        log.warning("GEMINI_API_KEY not set, using fallback text")
    result = validate_post(fallback_post(ctx), config)
    if not result.ok:
        raise ValueError(f"fallback text is invalid, fix seasonal_calendar.json: {result.errors}")
    return result.post, "fallback", None


def pick_background(ctx: dict, config: dict, seed: int, offline: bool, exclude: set,
                    background: Path | None = None, no_photo: bool = False):
    """Returns (PIL image or None, credit dict or None)."""
    if background:
        return Image.open(background).convert("RGB"), {"source": "manual", "file": Path(background).name}
    if no_photo:
        return None, None
    photo = find_photo(ctx, config, seed=seed, online=not offline, exclude=exclude)
    if photo:
        log.info("photo: %s", photo.credit.get("source"))
        return photo.image, photo.credit
    log.warning("no photo: add assets/photos/, set PIXABAY_API_KEY (free) or enable "
                "photos.gemini_image (paid); using the brand panel")
    return None, None


def render_post(post: dict, ctx: dict, config: dict, out_dir: Path, photo_img, *, source: str,
                model: str | None, credit: dict | None, revision: int = 0) -> tuple[dict, dict]:
    """Banners + the post record (the JSON that is staged and shown in the app)."""
    brand = load_json(BASE_DIR / "assets" / "brand.json")
    out_dir.mkdir(parents=True, exist_ok=True)
    if photo_img is not None:  # keep the exact background with the draft (needed for edits)
        photo_img.convert("RGB").save(out_dir / "background.jpg", "JPEG", quality=90)
    images = banner.render_all(post, ctx, brand, config, out_dir, photo_img)
    caption = final_caption(post, config)
    record = {
        "id": ctx["date"],
        "status": "draft",
        "revision": revision,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "language": config["language"]["code"],
        "text_source": source,
        "model": model,
        "banner_text": {k: post[k] for k in BANNER_KEYS},
        "caption_body": post["caption"],
        "caption": caption,
        "hashtags": post["hashtags"],
        "images": {k: v.name for k, v in images.items()},
        "photo_credit": credit,
        "ai_generated": bool(credit and "AI" in str(credit.get("source", ""))),
        "content_sha256": content_hash(caption, images),
        "context": ctx,
    }
    (out_dir / "post.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record, images


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the weekly nnclean post.")
    parser.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument("--offline", action="store_true", help="no network; fallback text, brand panel")
    parser.add_argument("--background", type=Path, help="local background photo")
    parser.add_argument("--no-photo", action="store_true", help="always use the brand panel")
    parser.add_argument("--out", type=Path, default=BASE_DIR / "out")
    parser.add_argument("--record", action="store_true", help="append this post to history.json")
    parser.add_argument("--stage", action="store_true", help="stage for approval (pending/ + docs/posts/)")
    parser.add_argument("--force", action="store_true", help="with --stage: replace an unpublished draft")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    config = load_config()
    history_path = BASE_DIR / config["rotation"]["history_file"]
    history = load_history(history_path)

    ctx = build_context(args.date, config, load_calendar(), history, offline=args.offline)
    log.info("topic=%s service=%s type=%s", ctx.topic_id, ctx.service, ctx.content_type)
    try:
        post, source, model = write_text(ctx, config, args.offline)
    except ValueError as exc:
        log.error("%s", exc)
        return 1
    recent = {h.get("photo") for h in history[-26:] if h.get("photo")}  # ~ half a year
    photo_img, credit = pick_background(ctx.to_dict(), config, args.date.toordinal(), args.offline, recent,
                                        args.background, args.no_photo)
    out_dir = args.out / ctx.date
    record, images = render_post(post, ctx.to_dict(), config, out_dir, photo_img, source=source, model=model,
                                 credit=credit)

    if args.stage:
        try:
            staged = Store(config).stage(record, images, force=args.force,
                                         background=out_dir / "background.jpg" if photo_img is not None else None)
        except StoreError as exc:
            log.error("%s", exc)
            return 1
        log.info("staged %s for approval, sha256 %s", staged["id"], staged["content_sha256"])
    if args.record:
        append_history(history_path, {"date": ctx.date, "service": ctx.service, "topic_id": ctx.topic_id,
                                      "content_type": ctx.content_type, "headline": post["headline"],
                                      "photo": (credit or {}).get("url") or (credit or {}).get("file")})
    print(f"{out_dir}/post.json")
    print(f"--- {post['headline']} / {post['subline']}\n{record['caption']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
