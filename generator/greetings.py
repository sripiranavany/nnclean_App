"""Holiday greeting posts (Weihnachten, Neujahr, Ostern, 1. August), configured in config.json "greetings".

    python greetings.py --date 2026-12-22 --stage   # stage every greeting due in the next 1-7 days
    python greetings.py --list --date 2027-01-01    # show the next greeting dates

Unlike the weekly post a greeting has a fixed publication time (e.g. 25 Dec, 08:00 Swiss time):
- The weekly run stages greetings whose date is 1 to `lead_days` days ahead, so the owner has
  time to approve. Post ID: <date>-1 (never clashes with a weekly post on the same day).
- Approving before publish_at only schedules it (publish.py: status "scheduled"); publish.yml's
  cron publishes it on the day. Approving later publishes at once, until publish_until.
- The text is a warm greeting, no offer: Gemini writes it with a greeting prompt and the same
  validator rules (Sie-form, no links/phone numbers/prices). Without Gemini the fixed text from
  config.json is used. Banners use the greeting layout (banner.py, info["kind"] == "greeting").
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

from context import BASE_DIR, easter_sunday, load_config
from validate import ValidationResult, validate_post

log = logging.getLogger("greetings")
SUFFIX = "-1"


# --------------------------------------------------------------------------- dates

def occasion_date(occ: dict, year: int) -> dt.date:
    if occ["date"] == "easter":
        return easter_sunday(year)
    month, day = (int(p) for p in occ["date"].split("-"))
    return dt.date(year, month, day)


def due_greetings(today: dt.date, config: dict) -> list[tuple[dict, dt.date]]:
    """Occasions whose date is 1..lead_days days after `today`."""
    gcfg = config.get("greetings") or {}
    if not gcfg.get("enabled"):
        return []
    lead = int(gcfg.get("lead_days", 7))
    found = []
    for occ in gcfg.get("occasions", []):
        for year in (today.year, today.year + 1):
            day = occasion_date(occ, year)
            if 1 <= (day - today).days <= lead:
                found.append((occ, day))
    return sorted(found, key=lambda item: item[1])


def post_id(day: dt.date) -> str:
    return day.isoformat() + SUFFIX


def publish_window(day: dt.date, config: dict) -> tuple[str, str]:
    """(publish_at, publish_until) as UTC ISO strings: the publish time on the day, and the end of
    the day `late_days` later (a Christmas greeting must not go out in January)."""
    gcfg = config["greetings"]
    tz = ZoneInfo(gcfg.get("timezone", "Europe/Zurich"))
    hour, minute = (int(p) for p in gcfg.get("publish_time", "08:00").split(":"))
    start = dt.datetime.combine(day, dt.time(hour, minute), tz)
    end = dt.datetime.combine(day + dt.timedelta(days=int(gcfg.get("late_days", 1))), dt.time(23, 59), tz)
    utc = dt.timezone.utc
    return (start.astimezone(utc).isoformat(timespec="seconds"),
            end.astimezone(utc).isoformat(timespec="seconds"))


# --------------------------------------------------------------------------- context + text

def build_context(occ: dict, day: dt.date, config: dict) -> dict:
    """Plain dict (stored in the post as "context"); keys match what photos.py and banner.py read."""
    queries = list(occ.get("photo_queries") or [occ["title"]])
    return {
        "kind": "greeting",
        "date": day.isoformat(),
        "year": day.year,
        "occasion": occ["id"],
        "title": occ["title"],
        "season": occ.get("season", ""),
        "topic_id": occ["id"],       # owner's photos: assets/photos/<occasion id>/
        "service": "greeting",
        "photo_query": queries[0],
        "photo_queries": queries,
        "image_scene": occ.get("image_scene", ""),
        "service_icon": "celebration",
    }


def _occasion(config: dict, occasion_id: str) -> dict:
    for occ in config["greetings"]["occasions"]:
        if occ["id"] == occasion_id:
            return occ
    raise KeyError(f"unknown greeting occasion {occasion_id!r}")


def _fmt(text: str, ctx: dict) -> str:
    return text.replace("{year}", str(ctx["year"]))


def fallback_text(ctx: dict, config: dict) -> dict:
    occ = _occasion(config, ctx["occasion"])
    return {
        "headline": _fmt(occ["headline"], ctx),
        "headline_accent": _fmt(occ["accent"], ctx),
        "ribbon": "",
        "subline": _fmt(occ["subline"], ctx),
        "highlights": [],
        "caption": _fmt(occ["caption"], ctx),
        "hashtags": list(occ.get("hashtags", [])),
    }


def response_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "headline": {"type": "STRING", "description": "Erster Teil des Grusses, 1 bis 3 Wörter"},
            "headline_accent": {"type": "STRING", "description": "Fortsetzung in Schreibschrift, 1 bis 4 Wörter"},
            "subline": {"type": "STRING", "description": "Kurzer Wunsch auf dem Banner, 1 bis 2 Sätze"},
            "caption": {"type": "STRING", "description": "Beitragstext ohne Hashtags und ohne Kontaktdaten"},
            "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["headline", "headline_accent", "subline", "caption", "hashtags"],
        "propertyOrdering": ["headline", "headline_accent", "subline", "caption", "hashtags"],
    }


def system_instruction(config: dict) -> str:
    lang, lim, biz, gcfg = config["language"], config["limits"], config["business"], config["greetings"]
    rules = "\n".join(f"- {r}" for r in lang["rules"])
    return f"""Sie schreiben Grussbotschaften zu Feiertagen für die Social-Media-Kanäle (Facebook, Instagram) \
von {biz['name']}, einem Reinigungs-, Umzugs- und Entsorgungsunternehmen in der Schweiz.

Sprache: {lang['name']}.
{rules}

Es ist ein herzlicher Gruss an Kundinnen und Kunden, KEINE Werbung: keine Angebote, keine Leistungsbeschreibung, \
keine Aufforderung zur Buchung. Ein kurzer Dank für das Vertrauen ist erwünscht.

Banner-Texte (werden auf ein Bild gesetzt, ohne Emojis und ohne Hashtags):
- headline: 1 bis 3 Wörter, höchstens {lim['headline_max_chars']} Zeichen (z. B. "Frohe").
- headline_accent: setzt den Gruss in Schreibschrift fort, höchstens {lim['accent_max_chars']} Zeichen \
(z. B. "Weihnachten"). headline und headline_accent ergeben zusammen den Gruss.
- subline: {lim['subline_min_chars']} bis {lim['subline_max_chars']} Zeichen, 1 bis 2 Sätze.

Beitragstext (caption): {gcfg.get('caption_min_chars', 120)} bis {gcfg.get('caption_max_chars', 700) - 100} Zeichen, \
höchstens {lim['emojis_max']} Emojis, warm und persönlich, aber formell.

Harte Regeln:
- KEINE Telefonnummern, E-Mail-Adressen, Links oder Webadressen. Die Kontaktdaten werden automatisch angefügt.
- KEINE Preise, Rabatte, Prozentangaben, Gutscheine oder Aktionen.
- KEINE Namen von Personen, Kundennamen oder Adressen. Unterschreiben Sie nicht mit Namen.
- Keine religiösen Belehrungen; ein freundlicher, allgemein gehaltener Gruss.
- Hashtags: 2 bis {lim['hashtags_max'] - len(config.get('base_hashtags', []))} Stück, jeweils mit #, ohne Leerzeichen.
- Antworten Sie ausschliesslich mit JSON gemäss Schema."""


def user_prompt(ctx: dict, config: dict, feedback: list[str] | None = None) -> str:
    occ = _occasion(config, ctx["occasion"])
    day = dt.date.fromisoformat(ctx["date"])
    parts = [
        f"Anlass: {occ['title']} am {day.strftime('%d.%m.%Y')}.",
        f"Inhalt: {_fmt(occ.get('hint', ''), ctx)}",
        f"Beispiel für den Banner-Gruss: \"{_fmt(occ['headline'], ctx)}\" + \"{_fmt(occ['accent'], ctx)}\".",
    ]
    if feedback:
        parts.append("Der letzte Entwurf wurde abgelehnt. Beheben Sie diese Punkte:\n"
                     + "\n".join(f"- {f}" for f in feedback))
    return "\n\n".join(parts)


def write_text(ctx: dict, config: dict, offline: bool) -> tuple[dict, str, str | None]:
    """Validated greeting text from Gemini, or the fixed text from config. Returns (post, source, model)."""
    from gemini import GeminiError, api_key_from_env, generate_json  # noqa: PLC0415 (avoid import cycle)
    api_key = None if offline else api_key_from_env()
    if api_key:
        gcfg = config["gemini"]
        feedback, result = None, None
        try:
            for attempt in range(1, gcfg.get("max_attempts", 3) + 1):
                raw = generate_json(system_instruction(config), user_prompt(ctx, config, feedback), gcfg["model"],
                                    api_key, response_schema(), gcfg.get("temperature", 0.8),
                                    gcfg.get("timeout_s", 60))
                result = validate_post(raw, config, kind="greeting")
                if result.ok:
                    return result.post, "gemini", gcfg["model"]
                log.warning("attempt %d rejected: %s", attempt, "; ".join(result.errors))
                feedback = result.errors
            log.warning("Gemini greeting failed validation, using the fixed text")
        except GeminiError as exc:
            log.warning("Gemini failed, using the fixed text: %s", exc)
    elif not offline:
        log.warning("GEMINI_API_KEY not set, using the fixed greeting text")
    result: ValidationResult = validate_post(fallback_text(ctx, config), config, kind="greeting")
    if not result.ok:
        raise ValueError(f"greeting text in config.json is invalid: {result.errors}")
    return result.post, "fallback", None


# --------------------------------------------------------------------------- generate + stage

def generate(occ: dict, day: dt.date, config: dict, out_root: Path, offline: bool = False,
             background: Path | None = None) -> tuple[dict, dict]:
    from generate import pick_background, render_post  # noqa: PLC0415
    ctx = build_context(occ, day, config)
    text, source, model = write_text(ctx, config, offline)
    photo_img, credit = pick_background(ctx, config, day.toordinal(), offline, set(), background)
    out_dir = out_root / post_id(day)
    record, images = render_post(text, ctx, config, out_dir, photo_img, source=source, model=model, credit=credit)
    publish_at, publish_until = publish_window(day, config)
    record.update(id=post_id(day), kind="greeting", occasion=occ["id"],
                  publish_at=publish_at, publish_until=publish_until)
    (out_dir / "post.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record, images


def stage_due(today: dt.date, config: dict, store, offline: bool = False) -> list[str]:
    """Stage every greeting due soon that is not staged yet. Returns the new post IDs."""
    staged = []
    for occ, day in due_greetings(today, config):
        pid = post_id(day)
        if store.post_path(pid).exists():
            log.info("greeting %s already staged", pid)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            record, images = generate(occ, day, config, Path(tmp), offline)
            bg = Path(tmp) / pid / "background.jpg"
            post = store.stage(record, images, background=bg if bg.exists() else None)
        log.info("staged greeting %s (%s), publish at %s, sha256 %s", pid, occ["id"], post["publish_at"],
                 post["content_sha256"])
        staged.append(pid)
    return staged


def main(argv: list[str] | None = None) -> int:
    from store import Store, StoreError  # noqa: PLC0415
    parser = argparse.ArgumentParser(description="Stage holiday greeting posts that are due soon.")
    parser.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today(), help="today")
    parser.add_argument("--stage", action="store_true", help="stage due greetings (pending/ + docs/posts/)")
    parser.add_argument("--list", action="store_true", help="show the next date of each occasion")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--out", type=Path, default=BASE_DIR / "out", help="without --stage: write here")
    parser.add_argument("--ids-file", type=Path, help="append staged post IDs here (one per line)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = load_config()

    if args.list:
        for occ in config["greetings"]["occasions"]:
            day = occasion_date(occ, args.date.year)
            day = day if day >= args.date else occasion_date(occ, args.date.year + 1)
            print(f"{day}  {occ['title']}  (publish {publish_window(day, config)[0]})")
        return 0
    due = due_greetings(args.date, config)
    if not due:
        log.info("no greeting due in the next %s days", config["greetings"].get("lead_days", 7))
        return 0
    try:
        if args.stage:
            ids = stage_due(args.date, config, Store(config), args.offline)
            if args.ids_file and ids:
                with args.ids_file.open("a", encoding="utf-8") as fh:
                    fh.write("".join(f"{i}\n" for i in ids))
        else:
            for occ, day in due:
                record, _ = generate(occ, day, config, args.out, args.offline)
                print(f"{args.out / record['id']}/  {record['banner_text']['headline']} "
                      f"{record['banner_text']['headline_accent']}\n{record['caption']}\n")
    except (ValueError, StoreError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
