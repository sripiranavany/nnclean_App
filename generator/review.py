"""Owner actions from the Android app on a staged post (run by .github/workflows/review.yml).

    python review.py <post_id> --expected-hash <sha> reject
    python review.py <post_id> --expected-hash <sha> regenerate [--what both|text|photo]
    python review.py <post_id> --expected-hash <sha> edit --edits-env REVIEW_EDITS

--expected-hash is the content hash the app showed: if the post changed in the meantime
(another regenerate, a publish) the action is refused, so the owner never acts on a stale preview.

Edits are owner input, but they go through exactly the same validator as Gemini output
(lengths, no links/phone numbers/prices, Sie-form, no painting, German) and the banners are
re-rendered by Pillow. The result is a new revision that again waits for approval in the app.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

import greetings
from context import PostContext, load_config
from generate import BANNER_KEYS, pick_background, render_post, write_text
from store import REJECTED, SCHEDULED, WAITING, Store, StoreError, check_post_id, content_hash
from validate import validate_post

log = logging.getLogger("review")
EDIT_KEYS = set(BANNER_KEYS) | {"caption", "hashtags"}
MAX_EDITS_BYTES = 8000


class ReviewError(ValueError):
    pass


def _load_waiting(store: Store, post_id: str, expected_hash: str, allow_rejected: bool = False) -> dict:
    post = store.load(check_post_id(post_id))
    # A scheduled greeting can still be changed or rejected until it is posted; a change needs a new approval.
    allowed = {WAITING, SCHEDULED, REJECTED} if allow_rejected else {WAITING, SCHEDULED}
    if post.get("status") not in allowed:
        raise ReviewError(f"post {post_id} is {post.get('status')}; only a post waiting for approval can change")
    if post.get("content_sha256") != expected_hash:
        raise ReviewError("the post changed since the app loaded it; reload and try again")
    return post


def _current_text(post: dict) -> dict:
    body = post.get("caption_body")
    if body is None:  # posts staged before caption_body existed
        raise ReviewError("this post has no editable caption (staged by an older version); regenerate it")
    return {**post["banner_text"], "caption": body, "hashtags": post.get("hashtags", [])}


def parse_edits(raw: str) -> dict:
    if len(raw.encode("utf-8")) > MAX_EDITS_BYTES:
        raise ReviewError("edits are too long")
    try:
        edits = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ReviewError(f"edits are not valid JSON: {exc.msg}") from None
    if not isinstance(edits, dict) or not edits:
        raise ReviewError("edits must be a non-empty JSON object")
    unknown = set(edits) - EDIT_KEYS
    if unknown:
        raise ReviewError(f"unknown fields: {', '.join(sorted(unknown))}")
    return edits


def _restage(store: Store, config: dict, post: dict, text: dict, photo_img, credit, source: str,
             model: str | None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / post["id"]
        record, images = render_post(text, post["context"], config, out, photo_img, source=source, model=model,
                                     credit=credit, revision=int(post.get("revision", 0)) + 1)
        record["id"] = post["id"]
        for key in ("kind", "occasion", "publish_at", "publish_until"):  # greeting fields
            if key in post:
                record[key] = post[key]
        bg = out / "background.jpg"
        return store.stage(record, images, force=True, background=bg if bg.exists() else None)


def _stored_background(store: Store, post_id: str):
    path = store.background_path(post_id)
    return Image.open(path).convert("RGB") if path.exists() else None


def reject(store: Store, post_id: str, expected_hash: str) -> dict:
    post = _load_waiting(store, post_id, expected_hash)
    post["status"] = REJECTED
    shutil.rmtree(store.image_dir(post_id), ignore_errors=True)  # nothing to serve any more
    post["images"], post["image_urls"] = {}, {}
    post["content_sha256"] = content_hash(post["caption"], {})  # what the app can still verify
    store.save(post)
    return post


def edit(store: Store, config: dict, post_id: str, expected_hash: str, edits: dict) -> dict:
    post = _load_waiting(store, post_id, expected_hash)
    text = {**_current_text(post), **edits}
    result = validate_post(text, config, kind=post.get("kind", "weekly"))
    if not result.ok:
        raise ReviewError("edit rejected: " + "; ".join(result.errors))
    return _restage(store, config, post, result.post, _stored_background(store, post_id), post.get("photo_credit"),
                    source="edited", model=post.get("model"))


def regenerate(store: Store, config: dict, post_id: str, expected_hash: str, what: str = "both",
               offline: bool = False) -> dict:
    post = _load_waiting(store, post_id, expected_hash, allow_rejected=True)
    greeting = post.get("kind") == "greeting"
    ctx_dict = post["context"]
    if what in ("both", "text"):
        if greeting:
            text, source, model = greetings.write_text(ctx_dict, config, offline)
        else:
            text, source, model = write_text(PostContext(**ctx_dict), config, offline)
    else:
        text, source, model = _current_text(post), post.get("text_source", "fallback"), post.get("model")
    if what in ("both", "photo"):
        credit = post.get("photo_credit") or {}
        used = {credit.get("url") or credit.get("file")} - {None}
        seed = ctx_dict["date"].replace("-", "")
        photo_img, credit = pick_background(ctx_dict, config, int(seed) + int(post.get("revision", 0)) + 1,
                                            offline, used)
    else:
        photo_img, credit = _stored_background(store, post_id), post.get("photo_credit")
    return _restage(store, config, post, text, photo_img, credit, source, model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reject, edit or regenerate a staged post.")
    parser.add_argument("post_id")
    parser.add_argument("--expected-hash", required=True, help="content_sha256 the app showed")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("reject")
    p_regen = sub.add_parser("regenerate")
    p_regen.add_argument("--what", choices=("both", "text", "photo"), default="both")
    p_regen.add_argument("--offline", action="store_true")
    p_edit = sub.add_parser("edit")
    p_edit.add_argument("--edits-env", default="REVIEW_EDITS", help="env var holding the edits JSON")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    config = load_config()
    store = Store(config)
    try:
        if args.action == "reject":
            post = reject(store, args.post_id, args.expected_hash)
        elif args.action == "edit":
            post = edit(store, config, args.post_id, args.expected_hash,
                        parse_edits(os.environ.get(args.edits_env, "")))
        else:
            post = regenerate(store, config, args.post_id, args.expected_hash, args.what, args.offline)
    except (ReviewError, StoreError) as exc:
        log.error("%s", exc)
        return 1
    log.info("%s %s: status %s, revision %s, sha256 %s", args.action, post["id"], post["status"],
             post.get("revision", 0), post["content_sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
