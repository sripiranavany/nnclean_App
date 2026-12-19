"""Minimal Gemini REST client (free tier) for caption + headline generation.

The API key is read from the GEMINI_API_KEY environment variable (a GitHub
Secret in CI) and sent only in the x-goog-api-key header, never in the URL.
"""

from __future__ import annotations

import json
import logging
import os

import requests

from context import PostContext
from prompt import build_system_instruction, build_user_prompt, response_schema
from validate import ValidationResult, validate_post

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
log = logging.getLogger(__name__)


class GeminiError(RuntimeError):
    pass


def api_key_from_env() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or None


def generate_json(system: str, user: str, model: str, api_key: str, schema: dict,
                  temperature: float = 0.8, timeout: float = 60) -> dict:
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    try:
        resp = requests.post(API_URL.format(model=model), headers=headers, json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise GeminiError(f"request failed: {type(exc).__name__}") from None
    if resp.status_code == 429:
        raise GeminiError("rate limit / free-tier quota exceeded (HTTP 429)")
    if resp.status_code != 200:
        raise GeminiError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        data = resp.json()
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts).strip()
    except (ValueError, KeyError, IndexError) as exc:
        raise GeminiError(f"unexpected response shape: {type(exc).__name__}") from None
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise GeminiError("model did not return valid JSON") from None


def write_post(ctx: PostContext, config: dict, api_key: str) -> ValidationResult:
    """Ask Gemini for the post; retry with validator feedback. Raises GeminiError if all attempts fail."""
    gcfg = config["gemini"]
    system = build_system_instruction(config)
    feedback: list[str] | None = None
    result: ValidationResult | None = None
    for attempt in range(1, gcfg.get("max_attempts", 3) + 1):
        raw = generate_json(system, build_user_prompt(ctx, feedback), gcfg["model"], api_key,
                            response_schema(config), gcfg.get("temperature", 0.8), gcfg.get("timeout_s", 60))
        result = validate_post(raw, config)
        if result.ok:
            return result
        log.warning("attempt %d rejected: %s", attempt, "; ".join(result.errors))
        feedback = result.errors
    raise GeminiError("output failed validation: " + "; ".join(result.errors if result else []))
