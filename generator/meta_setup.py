"""One-time helper: find the Facebook Page ID, the Instagram business account ID and a
long-lived Page token, to store as GitHub Secrets.

Steps (details in README "Facebook + Instagram setup"):
1. Graph API Explorer: pick your app, add the permissions pages_show_list,
   pages_read_engagement, pages_manage_posts, instagram_basic, instagram_content_publish,
   then "Generate Access Token" (short-lived user token).
2. Access Token Debugger: paste it, press "Extend Access Token" (long-lived, ~60 days).
3. Run this script and paste the long-lived token when asked (input is hidden):
       python meta_setup.py
   A Page token obtained from a long-lived user token does not expire (until revoked,
   password change, etc.).

The token is only read from the hidden prompt and sent in the Authorization header.
The Page token is printed once so you can copy it into the GitHub Secret META_PAGE_TOKEN;
clear the terminal afterwards.
"""

from __future__ import annotations

import getpass
import sys

import requests

from context import load_config


def main() -> int:
    version = load_config()["meta"]["graph_version"]
    token = getpass.getpass("Long-lived user access token (hidden): ").strip()
    if not token:
        print("no token given")
        return 1
    resp = requests.get(
        f"https://graph.facebook.com/{version}/me/accounts",
        headers={"Authorization": f"Bearer {token}"},
        params={"fields": "id,name,tasks,access_token,instagram_business_account{id,username}"},
        timeout=30,
    )
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200 or "error" in data:
        err = data.get("error", {})
        print(f"Graph error: HTTP {resp.status_code} {err.get('message', '')[:200]}")
        return 1
    pages = data.get("data", [])
    if not pages:
        print("No Pages found. Is the token for a Page admin, with pages_show_list granted?")
        return 1
    for page in pages:
        ig = page.get("instagram_business_account") or {}
        print("\n----------------------------------------------")
        print(f"Page:              {page.get('name')}")
        print(f"META_PAGE_ID       {page.get('id')}")
        print(f"META_IG_USER_ID    {ig.get('id', '(no Instagram professional account linked)')}"
              + (f"  (@{ig['username']})" if ig.get("username") else ""))
        print(f"Page tasks:        {', '.join(page.get('tasks', []))}")
        if input(f"Show the Page token for '{page.get('name')}'? [y/N] ").strip().lower() == "y":
            print(f"META_PAGE_TOKEN    {page.get('access_token')}")
            print("Copy it into the GitHub Secret META_PAGE_TOKEN, then clear the terminal (Ctrl+L).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
