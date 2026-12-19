"""Push notification to the owner's phone: "a new post waits for approval" (Firebase Cloud Messaging).

    FIREBASE_SERVICE_ACCOUNT='{...json...}' python notify.py 2027-03-15
    python notify.py 2027-03-15 --dry-run          # print the message, send nothing

Uses the FCM HTTP v1 API with a service account that has only the "Firebase Cloud Messaging API
Admin" role (GitHub Secret FIREBASE_SERVICE_ACCOUNT, the whole JSON key file). The message goes to a
topic the app subscribes to and carries ONLY the post ID plus a fixed German text: no secrets, no
caption. Without the secret this exits 0 with a warning, so the weekly run works before Firebase is set up.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys

import requests

from context import load_config
from store import check_post_id

log = logging.getLogger("notify")
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_HOST = "https://oauth2.googleapis.com/"
TOPIC_RE = re.compile(r"^[a-zA-Z0-9_.~%-]{1,64}$")
PROJECT_RE = re.compile(r"^[a-z][a-z0-9-]{4,61}[a-z0-9]$")


class NotifyError(RuntimeError):
    pass


def load_service_account(raw: str) -> dict:
    """Parse and sanity-check the key. The token_uri check stops a tampered key from sending the
    signed login assertion anywhere but Google."""
    try:
        info = json.loads(raw)
    except json.JSONDecodeError:
        raise NotifyError("FIREBASE_SERVICE_ACCOUNT is not valid JSON") from None
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise NotifyError("FIREBASE_SERVICE_ACCOUNT is not a service account key")
    for key in ("project_id", "client_email", "private_key"):
        if not info.get(key):
            raise NotifyError(f"service account key has no {key}")
    if not PROJECT_RE.match(info["project_id"]):
        raise NotifyError("service account has an invalid project_id")
    if not str(info.get("token_uri", TOKEN_HOST + "token")).startswith(TOKEN_HOST):
        raise NotifyError("service account token_uri is not Google's")
    return info


def access_token(info: dict) -> str:
    """Short-lived OAuth token for FCM (signed JWT exchanged at Google), via google-auth."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
    creds.refresh(Request())
    return creds.token


def build_message(post_id: str, config: dict) -> dict:
    cfg = config["notify"]
    topic = cfg["topic"]
    if not TOPIC_RE.match(topic):
        raise NotifyError("invalid notify.topic in config.json")
    day = dt.date.fromisoformat(post_id[:10]).strftime("%d.%m.%Y")
    return {
        "message": {
            "topic": topic,
            "notification": {"title": cfg["title"], "body": cfg["body"].format(date=day)},
            "data": {"post_id": post_id},
            "android": {
                "priority": "HIGH",
                "ttl": f"{int(cfg.get('ttl_s', 604800))}s",
                "notification": {"channel_id": cfg.get("channel_id", "posts"), "tag": f"post-{post_id}"},
            },
        }
    }


def send(post_id: str, config: dict, info: dict, session=None, token_fn=access_token) -> str:
    message = build_message(check_post_id(post_id), config)
    token = token_fn(info)
    url = f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send"
    resp = (session or requests).post(url, json=message, timeout=30,
                                      headers={"Authorization": f"Bearer {token}"})
    if resp.status_code != 200:
        try:  # FCM errors are {"error": {"status": ..., "message": ...}}; never echo the request
            err = resp.json().get("error", {})
            detail = f"{err.get('status', '')} {str(err.get('message', ''))[:200]}".strip()
        except ValueError:
            detail = ""
        raise NotifyError(f"FCM returned HTTP {resp.status_code} {detail}".strip())
    return resp.json().get("name", "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Notify the approval app about a new post.")
    parser.add_argument("post_id")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = load_config()
    try:
        check_post_id(args.post_id)
        if args.dry_run:
            print(json.dumps(build_message(args.post_id, config), ensure_ascii=False, indent=2))
            return 0
        raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
        if not raw:
            log.warning("FIREBASE_SERVICE_ACCOUNT not set: no push sent (the post is still in the app)")
            return 0
        name = send(args.post_id, config, load_service_account(raw))
    except NotifyError as exc:
        log.error("%s", exc)
        return 1
    except Exception as exc:  # google-auth errors can quote the response; keep the log minimal
        log.error("push failed: %s", type(exc).__name__)
        return 1
    log.info("push sent for %s (%s)", args.post_id, name.rsplit("/", 1)[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
