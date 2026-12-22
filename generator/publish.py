"""Publish an approved post to the Facebook Page and Instagram (Graph API).

    python publish.py 2027-03-15 --approved-hash <sha256 shown in the app>
    python publish.py 2027-03-15 --approved-hash <sha256> --dry-run    # all checks, no posting
    python publish.py --due                                             # post scheduled greetings now due

Security (see CLAUDE.md):
- Input is ONLY the post ID (+ the hash the owner approved). Caption and images are loaded
  from the repo, never from the workflow input.
- The SHA-256 over caption + banners is recomputed and must match both the stored hash and
  the approved hash, so only exactly what the owner saw can be published.
- Idempotent: each platform's result is saved right after it succeeds; a re-run skips
  platforms that are done, and a published post is never posted again.
- Greetings (publish_at/publish_until in the post): approving before publish_at only verifies
  and records the approval (status "scheduled", approved_sha256); `--due` (publish.yml cron)
  re-verifies the content against that approval and posts it on the day. After publish_until
  nothing is posted (status "expired"), so a Christmas greeting never goes out in January.
- Tokens come from the environment (GitHub Secrets) and are sent in the Authorization header
  or POST body, never in URLs, and are never printed.

Environment: META_PAGE_ID, META_IG_USER_ID, META_PAGE_TOKEN, optional META_APP_SECRET
(adds appsecret_proof; enable "Require App Secret" in the Meta app settings).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import logging
import os
import re
import sys
import time
from dataclasses import dataclass

import requests

from context import load_config
from store import EXPIRED, PARTIAL, PUBLISHED, SCHEDULED, WAITING, Store, StoreError, content_hash

GRAPH = "https://graph.facebook.com/{version}"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
log = logging.getLogger("publish")


class PublishError(RuntimeError):
    pass


@dataclass
class MetaCredentials:
    page_id: str
    ig_user_id: str
    page_token: str
    app_secret: str | None = None

    @classmethod
    def from_env(cls, platforms: list[str]) -> "MetaCredentials":
        env = os.environ
        creds = cls(env.get("META_PAGE_ID", ""), env.get("META_IG_USER_ID", ""),
                    env.get("META_PAGE_TOKEN", ""), env.get("META_APP_SECRET") or None)
        missing = [n for n, v, need in (("META_PAGE_TOKEN", creds.page_token, True),
                                        ("META_PAGE_ID", creds.page_id, "facebook" in platforms),
                                        ("META_IG_USER_ID", creds.ig_user_id, "instagram" in platforms))
                   if need and not v]
        if missing:
            raise PublishError("missing environment: " + ", ".join(missing))
        for name, value in (("META_PAGE_ID", creds.page_id), ("META_IG_USER_ID", creds.ig_user_id)):
            if value and not value.isdigit():
                raise PublishError(f"{name} must be the numeric ID")
        return creds

    def __repr__(self) -> str:  # never show the token
        return f"MetaCredentials(page_id={self.page_id!r}, ig_user_id={self.ig_user_id!r}, page_token=***)"


class Graph:
    """Tiny Graph API client: token in the Authorization header, appsecret_proof in the body."""

    def __init__(self, creds: MetaCredentials, version: str, session: requests.Session | None = None,
                 timeout: float = 60):
        self.base = GRAPH.format(version=version)
        self.creds = creds
        self.http = session or requests.Session()
        self.timeout = timeout

    def _auth(self) -> tuple[dict, dict]:
        headers = {"Authorization": f"Bearer {self.creds.page_token}"}
        extra = {}
        if self.creds.app_secret:
            extra["appsecret_proof"] = hmac.new(self.creds.app_secret.encode(), self.creds.page_token.encode(),
                                                hashlib.sha256).hexdigest()
        return headers, extra

    def _check(self, resp: requests.Response, what: str) -> dict:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code != 200 or "error" in data:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            # Graph error bodies do not contain the token; keep the message short anyway.
            raise PublishError(f"{what} failed: HTTP {resp.status_code} code={err.get('code')} "
                               f"subcode={err.get('error_subcode')} {str(err.get('message', ''))[:200]}")
        return data

    def post(self, path: str, data: dict, files: dict | None = None, what: str = "request") -> dict:
        headers, extra = self._auth()
        resp = self.http.post(f"{self.base}/{path}", headers=headers, data={**data, **extra}, files=files,
                              timeout=self.timeout)
        return self._check(resp, what)

    def get(self, path: str, fields: str, what: str = "request") -> dict:
        headers, extra = self._auth()
        params = {"fields": fields, **extra}  # appsecret_proof is a hash, not a secret
        resp = self.http.get(f"{self.base}/{path}", headers=headers, params=params, timeout=self.timeout)
        return self._check(resp, what)


# --------------------------------------------------------------------------- checks

def verify_post(store: Store, post: dict, approved_hash: str, config: dict) -> dict:
    """All content checks before anything is sent. Returns the image paths."""
    if not HASH_RE.match(approved_hash or ""):
        raise PublishError("approved hash must be 64 lowercase hex characters")
    if post.get("status") not in (WAITING, PARTIAL, SCHEDULED):
        raise PublishError(f"post status is {post.get('status')!r}, expected {WAITING!r}, {SCHEDULED!r} "
                           f"or {PARTIAL!r}")
    images = store.image_paths(post)
    for kind in ("feed", "story"):
        if kind not in images or not images[kind].exists():
            raise PublishError(f"missing {kind} image")
    actual = content_hash(post["caption"], images)
    if not hmac.compare_digest(actual, post.get("content_sha256", "")):
        raise PublishError("content changed after staging (hash mismatch with pending JSON)")
    if not hmac.compare_digest(actual, approved_hash):
        raise PublishError("content does not match what was approved (hash mismatch)")
    meta = config["meta"]
    caption = post["caption"]
    if len(caption) > meta["caption_max_chars"]:
        raise PublishError(f"caption longer than {meta['caption_max_chars']} characters")
    if caption.count("#") > meta["hashtags_max"]:
        raise PublishError(f"more than {meta['hashtags_max']} hashtags")
    feed = images["feed"]
    if feed.suffix.lower() not in (".jpg", ".jpeg"):
        raise PublishError("Instagram needs a JPEG feed image")
    if feed.stat().st_size > 4 * 1024 * 1024:
        raise PublishError("feed image larger than 4 MB (Facebook limit)")
    return images


def wait_for_public_image(url: str, expected_sha256: str, wait_s: float, session=None, sleep=time.sleep) -> None:
    """Instagram fetches the image from this URL. Make sure GitHub Pages serves exactly the
    approved bytes (deploys can lag a minute or two) before handing the URL to Meta."""
    http = session or requests
    deadline = time.monotonic() + wait_s
    while True:
        try:
            resp = http.get(url, timeout=30)
            if resp.status_code == 200 and hashlib.sha256(resp.content).hexdigest() == expected_sha256:
                return
            state = f"HTTP {resp.status_code}" if resp.status_code != 200 else "different bytes"
        except requests.RequestException as exc:
            state = type(exc).__name__
        if time.monotonic() >= deadline:
            raise PublishError(f"public image not ready at {url}: {state}")
        log.info("waiting for GitHub Pages (%s)", state)
        sleep(15)


# --------------------------------------------------------------------------- platforms

def publish_facebook(graph: Graph, creds: MetaCredentials, post: dict, feed_path) -> dict:
    """Upload the verified local bytes directly (no URL involved)."""
    with open(feed_path, "rb") as fh:
        data = graph.post(f"{creds.page_id}/photos", {"caption": post["caption"], "published": "true"},
                          files={"source": (feed_path.name, fh, "image/jpeg")}, what="Facebook photo")
    return {"id": data.get("id"), "post_id": data.get("post_id")}


def publish_instagram(graph: Graph, creds: MetaCredentials, post: dict, image_url: str, wait_s: float,
                      sleep=time.sleep) -> dict:
    params = {"image_url": image_url, "caption": post["caption"]}
    if post.get("ai_generated"):
        params["is_ai_generated"] = "true"
    container = graph.post(f"{creds.ig_user_id}/media", params, what="Instagram container")["id"]
    deadline = time.monotonic() + wait_s
    while True:
        status = graph.get(container, "status_code", what="Instagram container status").get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED") or time.monotonic() >= deadline:
            raise PublishError(f"Instagram container {container} status {status}")
        sleep(15)
    data = graph.post(f"{creds.ig_user_id}/media_publish", {"creation_id": container},
                      what="Instagram publish")
    return {"id": data.get("id"), "container_id": container}


# --------------------------------------------------------------------------- main flow

def _utc(value: str) -> dt.datetime:
    when = dt.datetime.fromisoformat(value)
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def run(post_id: str, approved_hash: str, config: dict, store: Store, platforms: list[str],
        dry_run: bool = False, graph: Graph | None = None, creds: MetaCredentials | None = None,
        sleep=time.sleep, http=None, now: dt.datetime | None = None) -> dict:
    now = now or _now()
    post = store.load(post_id)
    if post.get("status") == PUBLISHED:
        log.info("post %s already published; nothing to do", post_id)
        return post
    if post.get("status") == EXPIRED:
        raise PublishError(f"post {post_id} expired on {post.get('publish_until')}; not publishing")
    images = verify_post(store, post, approved_hash, config)
    if post.get("publish_until") and now > _utc(post["publish_until"]):
        if not dry_run:
            post["status"] = EXPIRED
            store.save(post)
        raise PublishError(f"post {post_id} was due by {post['publish_until']}; too late, marked expired")
    if post.get("publish_at") and now < _utc(post["publish_at"]) and post.get("status") in (WAITING, SCHEDULED):
        # Approved early: record the approval; publish.py --due posts it at publish_at.
        if not dry_run:
            post.update(status=SCHEDULED, approved_sha256=approved_hash,
                        approved_at=now.isoformat(timespec="seconds"))
            store.save(post)
        log.info("post %s approved; scheduled for %s", post_id, post["publish_at"])
        return post
    todo = [p for p in platforms if not (post.get("publish") or {}).get(p)]
    log.info("post %s verified (sha256 %s); to publish: %s", post_id, approved_hash[:12], todo or "nothing")
    meta = config["meta"]
    if dry_run:
        log.info("dry run: not posting")
        return post

    creds = creds or MetaCredentials.from_env(todo)
    graph = graph or Graph(creds, meta["graph_version"])
    post.setdefault("publish", {})
    errors = []
    for platform in todo:
        try:
            if platform == "facebook":
                result = publish_facebook(graph, creds, post, images["feed"])
            elif platform == "instagram":
                url = post.get("image_urls", {}).get("feed") or store.public_url(post_id, images["feed"].name)
                wait_for_public_image(url, hashlib.sha256(images["feed"].read_bytes()).hexdigest(),
                                      meta["public_url_wait_s"], session=http, sleep=sleep)
                result = publish_instagram(graph, creds, post, url, meta["container_wait_s"], sleep=sleep)
            else:
                raise PublishError(f"unknown platform {platform}")
        except (PublishError, StoreError, requests.RequestException, OSError) as exc:
            msg = str(exc) if isinstance(exc, (PublishError, StoreError)) else type(exc).__name__
            log.error("%s: %s", platform, msg)
            errors.append(f"{platform}: {msg}")
            continue
        post["publish"][platform] = {**result, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        done = all(post["publish"].get(p) for p in platforms)
        post["status"] = PUBLISHED if done else PARTIAL
        store.save(post)  # save after each platform: a re-run never posts twice
        log.info("%s: published (%s)", platform, result.get("id"))
    if errors:
        post["last_error"] = "; ".join(errors)[:500]
        store.save(post)
        raise PublishError("; ".join(errors))
    post.pop("last_error", None)
    store.save(post)
    return post


def run_due(config: dict, store: Store, platforms: list[str], now: dt.datetime | None = None, **kwargs) -> list[str]:
    """Publish every scheduled post whose publish_at has come. The approval recorded when the owner
    approved (approved_sha256) must still match the content. Returns the IDs posted; raises if one failed."""
    now = now or _now()
    done, errors = [], []
    for post_id in store.post_ids():
        post = store.load(post_id)
        if post.get("status") != SCHEDULED or now < _utc(post["publish_at"]):
            continue
        try:
            run(post_id, post.get("approved_sha256", ""), config, store, platforms, now=now, **kwargs)
            done.append(post_id)
        except (PublishError, StoreError) as exc:
            log.error("%s: %s", post_id, exc)
            errors.append(post_id)
    if not done and not errors:
        log.info("no scheduled post due")
    if errors:
        raise PublishError("failed: " + ", ".join(errors))
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish an approved post to Facebook and Instagram.")
    parser.add_argument("post_id", nargs="?")
    parser.add_argument("--approved-hash", help="SHA-256 shown on the approval screen")
    parser.add_argument("--due", action="store_true", help="publish scheduled posts that are due now")
    parser.add_argument("--platforms", default=None, help="comma list, default from config")
    parser.add_argument("--dry-run", action="store_true", help="run all checks, post nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)  # never log request lines

    config = load_config()
    platforms = args.platforms.split(",") if args.platforms else list(config["meta"]["platforms"])
    if args.due == bool(args.post_id) or (args.post_id and not args.approved_hash):
        parser.error("give either --due, or a post ID with --approved-hash")
    try:
        if args.due:
            run_due(config, Store(config), platforms, dry_run=args.dry_run)
        else:
            run(args.post_id, args.approved_hash.strip().lower(), config, Store(config), platforms, args.dry_run)
    except (PublishError, StoreError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
