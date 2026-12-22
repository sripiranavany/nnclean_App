"""Pending-post storage in the (public) repo, and the content hash.

Layout (relative to the repo root, configurable in config.json "storage"):
    pending/<id>.json           post state: caption, banner text, hash, status, publish results
    pending/backgrounds/<id>.jpg  the background photo (needed to re-render after an edit)
    docs/posts/<id>/feed-<hash>.jpg   banners served by GitHub Pages (Instagram needs a public URL)
    docs/posts/<id>/story-<hash>.jpg  (the hash in the name changes with every revision)

Status flow:
    approved_pending      staged, waiting for the owner's approval in the app
    scheduled             greeting approved before its publish_at; publish.py --due posts it on the day
    expired               greeting not published before publish_until (never posted late)
    partially_published   one platform done, the other failed (a re-run only does the missing one)
    published             both done; publishing again is a no-op
    rejected              owner rejected it in the app (review.py)

Everything here is public: only content meant to be published goes into these files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from context import BASE_DIR

REPO_ROOT = BASE_DIR.parent
POST_ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(-\d{1,2})?$")
WAITING, PARTIAL, PUBLISHED, REJECTED = "approved_pending", "partially_published", "published", "rejected"
SCHEDULED, EXPIRED = "scheduled", "expired"


class StoreError(ValueError):
    pass


def check_post_id(post_id: str) -> str:
    """Post IDs come from workflow input: allow only YYYY-MM-DD[-N] (no paths)."""
    if not isinstance(post_id, str) or not POST_ID_RE.match(post_id):
        raise StoreError(f"invalid post id: {post_id!r}")
    return post_id


def content_hash(caption: str, images: dict[str, Path]) -> str:
    """SHA-256 over the exact caption and banner bytes. Shown on the approval screen and
    re-checked before publishing, so only the approved content can go out."""
    h = hashlib.sha256()
    h.update(b"caption\0" + caption.encode("utf-8"))
    for name in sorted(images):
        h.update(b"\0" + name.encode() + b"\0" + Path(images[name]).read_bytes())
    return h.hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Store:
    def __init__(self, config: dict, root: Path = REPO_ROOT):
        cfg = config.get("storage", {})
        self.root = Path(root)
        self.pending_dir = self.root / cfg.get("pending_dir", "pending")
        self.pages_dir = self.root / cfg.get("pages_dir", "docs/posts")
        self.public_base_url = cfg.get("public_base_url", "").rstrip("/")

    def post_path(self, post_id: str) -> Path:
        return self.pending_dir / f"{check_post_id(post_id)}.json"

    def image_dir(self, post_id: str) -> Path:
        return self.pages_dir / check_post_id(post_id)

    def image_paths(self, post: dict) -> dict[str, Path]:
        out = {}
        for kind, name in post["images"].items():
            if "/" in name or "\\" in name or name.startswith("."):
                raise StoreError(f"invalid image name {name!r}")
            out[kind] = self.image_dir(post["id"]) / name
        return out

    def public_url(self, post_id: str, name: str) -> str:
        if not self.public_base_url.startswith("https://"):
            raise StoreError("storage.public_base_url must be the https GitHub Pages URL")
        return f"{self.public_base_url}/{check_post_id(post_id)}/{name}"

    def load(self, post_id: str) -> dict:
        path = self.post_path(post_id)
        if not path.exists():
            raise StoreError(f"no pending post {post_id}")
        post = json.loads(path.read_text(encoding="utf-8"))
        if post.get("id") != post_id:
            raise StoreError("post id does not match its file name")
        return post

    def save(self, post: dict) -> Path:
        """Atomic write, so a crash never leaves half a JSON file."""
        path = self.post_path(post["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(post, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, path)
        return path

    def post_ids(self) -> list[str]:
        return sorted(p.stem for p in self.pending_dir.glob("*.json") if POST_ID_RE.match(p.stem))

    def background_path(self, post_id: str) -> Path:
        return self.pending_dir / "backgrounds" / f"{check_post_id(post_id)}.jpg"

    def stage(self, record: dict, images: dict[str, Path], force: bool = False,
              background: Path | None = None) -> dict:
        """Copy banners to the Pages folder and write pending/<id>.json (status approved_pending).
        A published (or partly published) post is never overwritten, not even with force."""
        post_id = check_post_id(record["id"])
        if self.post_path(post_id).exists():
            existing = self.load(post_id)
            if existing.get("status") in (PUBLISHED, PARTIAL):
                raise StoreError(f"post {post_id} is already {existing['status']}; not overwriting")
            if not force:
                raise StoreError(f"post {post_id} already staged; use --force to replace the draft")
        bg = self.background_path(post_id)
        if background:
            bg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(background, bg)
        elif bg.exists():
            bg.unlink()
        target = self.image_dir(post_id)
        target.mkdir(parents=True, exist_ok=True)
        for old in target.glob("*.jpg"):  # earlier revisions of this draft
            old.unlink()
        names = {}
        for kind, src in images.items():
            # Name carries a content hash: a new revision gets a new URL, so no stale CDN/app cache.
            name = f"{kind}-{file_sha256(src)[:10]}{Path(src).suffix}"
            shutil.copyfile(src, target / name)
            names[kind] = name
        record = {k: v for k, v in record.items() if k not in ("approved_sha256", "approved_at", "last_error")}
        post = {
            **record,
            "status": WAITING,  # every new revision needs a new approval
            "images": names,
            "image_urls": {k: self.public_url(post_id, n) for k, n in names.items()}
            if self.public_base_url else {},
            "publish": {"facebook": None, "instagram": None},
        }
        post["content_sha256"] = content_hash(post["caption"], self.image_paths(post))
        self.save(post)
        return post
