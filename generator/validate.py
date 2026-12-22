"""Validate and normalise LLM output before it can reach a banner or the approval screen."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

URL_RE = re.compile(r"(https?://|www\.|\b[\w-]+\.(ch|com|de|net|org|io|li|at|fr|it)\b)", re.I)
EMAIL_RE = re.compile(r"\S+@\S+")
PHONE_RE = re.compile(r"\+?\d[\d\s/.\-()]{5,}\d")
PRICE_RE = re.compile(
    r"(\bCHF\b|\bFr\.|\bSFr\b|\bEUR\b|€|\$|\d+\s?%|\bprozent\w*|\brabatt\w*|\bgratis\b|\bkostenlos\w*"
    r"|\bgutschein\w*|\baktion(en)?\b)", re.I)
INFORMAL_RE = re.compile(r"\b([Dd]u|[Dd]ich|[Dd]ir|[Dd]ein\w*|[Ee]uch|[Ee]uer|[Ee]ure\w*)\b")
BANNER_TEXT_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ0-9 .,:;!?'’\"„“”«»()&/+\-–—]+$")
HASHTAG_RE = re.compile(r"^#[^\W_][\w]{1,29}$")
MARKDOWN_RE = re.compile(r"(\*\*|__|^#{1,6}\s)", re.M)

EN_WORDS = {"the", "and", "your", "you", "with", "for", "our", "this", "is", "are", "of", "we", "to"}
DE_WORDS = {"und", "die", "der", "das", "sie", "ihr", "ihre", "ihnen", "mit", "für", "ist", "sind",
            "wir", "in", "zu", "den", "dem", "auf", "ein", "eine", "nicht", "uns", "oder"}


@dataclass
class ValidationResult:
    post: dict
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def swiss_spelling(text: str) -> str:
    return text.replace("ß", "ss").replace("ẞ", "SS")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text))
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    text = MARKDOWN_RE.sub("", swiss_spelling(text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def count_emojis(text: str) -> int:
    return sum(1 for c in text if unicodedata.category(c) == "So")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zäöüéèàA-ZÄÖÜÉÈÀ]+", text.lower())


def validate_post(raw: dict, config: dict, kind: str = "weekly") -> ValidationResult:
    """kind "greeting": a holiday greeting has no ribbon and no highlights, and its own caption length."""
    greeting = kind == "greeting"
    lim = dict(config["limits"])
    if greeting:
        gcfg = config.get("greetings", {})
        lim.update(highlights_min=0, highlights_max=0,
                   caption_min_chars=gcfg.get("caption_min_chars", 120),
                   caption_max_chars=gcfg.get("caption_max_chars", 700))
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ValidationResult({}, ["Antwort ist kein JSON-Objekt."])

    banner_fields = {
        "headline": (1, lim["headline_max_chars"]),
        "headline_accent": (1, lim["accent_max_chars"]),
        "ribbon": (1, lim["ribbon_max_chars"]),
        "subline": (lim["subline_min_chars"], lim["subline_max_chars"]),
    }
    if greeting:
        del banner_fields["ribbon"]
    post = {k: _normalise(raw.get(k, "")).replace("\n", " ") for k in banner_fields}
    if greeting:
        post["ribbon"] = ""
    post["caption"] = _normalise(raw.get("caption", ""))
    tags_in = raw.get("hashtags") or []
    if not isinstance(tags_in, list):
        tags_in = []

    for key, (min_len, max_len) in banner_fields.items():
        value = post[key]
        if not value:
            errors.append(f"{key} fehlt.")
        elif not min_len <= len(value) <= max_len:
            errors.append(f"{key} ist {len(value)} Zeichen lang, erlaubt sind {min_len} bis {max_len}.")
        elif not BANNER_TEXT_RE.match(value):
            errors.append(f"{key} enthält Zeichen, die auf dem Banner nicht erlaubt sind (z. B. Emojis).")

    icons = set(config.get("highlight_icons", []))
    highlights = []
    raw_hl = raw.get("highlights") if isinstance(raw.get("highlights"), list) else []
    for item in raw_hl[: lim["highlights_max"]]:
        if not isinstance(item, dict):
            continue
        text = _normalise(item.get("text", "")).replace("\n", " ")
        icon = str(item.get("icon", ""))
        if not text or len(text) > lim["highlight_max_chars"] or not BANNER_TEXT_RE.match(text):
            errors.append(f"Highlight ungültig oder länger als {lim['highlight_max_chars']} Zeichen: {text[:40]!r}.")
            continue
        highlights.append({"icon": icon if icon in icons else "task_alt", "text": text})
    if len(highlights) < lim["highlights_min"]:
        errors.append(f"Mindestens {lim['highlights_min']} gültige highlights.")
    post["highlights"] = highlights

    caption = post["caption"]
    if len(caption) < lim["caption_min_chars"]:
        errors.append(f"Beitragstext ist zu kurz ({len(caption)} Zeichen, mindestens {lim['caption_min_chars']}).")
    if len(caption) > lim["caption_max_chars"]:
        errors.append(f"Beitragstext ist zu lang ({len(caption)} Zeichen, höchstens {lim['caption_max_chars']}).")
    if count_emojis(caption) > lim["emojis_max"]:
        errors.append(f"Höchstens {lim['emojis_max']} Emojis.")
    if "#" in caption:
        errors.append("Keine Hashtags im Beitragstext, nur im Feld hashtags.")

    all_text = "\n".join([*(post[k] for k in banner_fields), *(h["text"] for h in highlights), caption])
    checks = [
        (URL_RE, "Keine Links oder Webadressen."),
        (EMAIL_RE, "Keine E-Mail-Adressen."),
        (PHONE_RE, "Keine Telefonnummern oder langen Zahlenfolgen."),
        (PRICE_RE, "Keine Preise, Rabatte, Prozente, Gutscheine oder Aktionen."),
        (INFORMAL_RE, "Formelle Sie-Form verwenden, kein du/dein/euch."),
    ]
    for regex, message in checks:
        if regex is PHONE_RE:
            # Dates like 31.03. are fine; 7+ digits in one run looks like a phone number.
            hit = any(sum(ch.isdigit() for ch in m.group(0)) >= 7 for m in regex.finditer(all_text))
        else:
            hit = bool(regex.search(all_text))
        if hit:
            errors.append(message)
    for pattern in config.get("forbidden_patterns", []):
        match = re.search(pattern, all_text, re.I)
        if match:
            errors.append(f"Nicht angebotene Leistung erwähnt: {match.group(0)!r}.")

    if config["language"]["code"].startswith("de"):
        words = _words(caption)
        en = sum(1 for w in words if w in EN_WORDS)
        de = sum(1 for w in words if w in DE_WORDS)
        if en >= 3 or de < 3:
            errors.append("Der Text muss auf Deutsch sein.")

    base = config.get("base_hashtags", [])
    seen = {t.lower() for t in base}
    tags: list[str] = []
    for tag in tags_in:
        tag = swiss_spelling(str(tag).strip().replace(" ", ""))
        if not tag.startswith("#"):
            tag = "#" + tag
        if not HASHTAG_RE.match(tag):
            errors.append(f"Ungültiger Hashtag: {tag[:40]!r}.")
            continue
        if tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    post["hashtags"] = (list(base) + tags)[: lim["hashtags_max"]]
    return ValidationResult(post, errors)


def final_caption(post: dict, config: dict) -> str:
    """Caption as it will be published: LLM text + our contact footer + hashtags."""
    footer = config["caption_footer"].format(**config["business"])
    return f"{post['caption']}\n\n{footer}\n\n{' '.join(post['hashtags'])}"
