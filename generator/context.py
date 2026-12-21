"""Build the weekly post context: date, season, holidays, weather, topic and content type.

Holiday names and weather values come from external APIs and are treated as
untrusted data. They are sanitised here and passed to the LLM only inside a
clearly marked data block (see prompt.py).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import random
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent
log = logging.getLogger(__name__)

NAGER_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/CH"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
HTTP_TIMEOUT = 15

WEEKDAYS_DE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
SEASONS_DE = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Frühling", 4: "Frühling", 5: "Frühling",
              6: "Sommer", 7: "Sommer", 8: "Sommer", 9: "Herbst", 10: "Herbst", 11: "Herbst"}


# --------------------------------------------------------------------------- config / history

def load_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_config(path: Path | str = BASE_DIR / "config.json") -> dict:
    return load_json(path)


def load_calendar(path: Path | str = BASE_DIR / "seasonal_calendar.json") -> list[dict]:
    return load_json(path)["topics"]


def load_history(path: Path | str) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return load_json(path)


def append_history(path: Path | str, entry: dict, max_entries: int = 200) -> None:
    history = load_history(path)
    if entry.get("date"):  # a re-generated post for the same day replaces its entry
        history = [h for h in history if h.get("date") != entry["date"]]
    history.append(entry)
    Path(path).write_text(json.dumps(history[-max_entries:], ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")


# --------------------------------------------------------------------------- dates

def easter_sunday(year: int) -> dt.date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return dt.date(year, month, day)


def season_of(day: dt.date) -> str:
    return SEASONS_DE[day.month]


def _mmdd(value: str) -> tuple[int, int]:
    month, day = value.split("-")
    return int(month), int(day)


def window_active(window: dict, day: dt.date) -> bool:
    if window.get("anchor") == "easter":
        offset = (day - easter_sunday(day.year)).days
        return window["from"] <= offset <= window["to"]
    start, end, cur = _mmdd(window["start"]), _mmdd(window["end"]), (day.month, day.day)
    if start <= end:
        return start <= cur <= end
    return cur >= start or cur <= end  # wraps over New Year


def topic_active(topic: dict, day: dt.date) -> bool:
    return any(window_active(w, day) for w in topic.get("windows", []))


# --------------------------------------------------------------------------- untrusted external data

_CONTROL = re.compile(r"[\x00-\x1f\x7f<>{}\[\]`]")


def clean_external_text(text: Any, max_len: int = 60) -> str:
    """Strip control/markup characters from API text and cap its length."""
    return _CONTROL.sub("", str(text)).strip()[:max_len]


def fetch_holidays(day: dt.date, cantons: list[str] | str, lookahead: int = 14, lookbehind: int = 2,
                   min_share: float = 0.5) -> list[dict]:
    """Public holidays within [day - lookbehind, day + lookahead] that are nationwide or valid in at
    least min_share of the service-area cantons (so a holiday of one canton alone is not used)."""
    cantons = [cantons] if isinstance(cantons, str) else list(cantons)
    first, last = day - dt.timedelta(days=lookbehind), day + dt.timedelta(days=lookahead)
    seen, result = set(), []
    for year in sorted({first.year, last.year}):
        resp = requests.get(NAGER_URL.format(year=year), timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        for item in resp.json():
            try:
                date = dt.date.fromisoformat(str(item["date"]))
            except (KeyError, ValueError):
                continue
            if not (first <= date <= last):
                continue
            counties = set(item.get("counties") or [])
            share = sum(c in counties for c in cantons) / len(cantons) if cantons else 0
            if not (item.get("global") or (cantons and share >= min_share)):
                continue
            name = clean_external_text(item.get("localName", ""))
            if not name or (date, name) in seen:
                continue
            seen.add((date, name))
            result.append({"date": date.isoformat(), "name": name, "days_from_now": (date - day).days})
    return sorted(result, key=lambda h: h["date"])


WMO_LABELS_DE = [
    ((0,), "sonnig"), ((1, 2, 3), "bewölkt"), ((45, 48), "neblig"),
    ((51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82), "regnerisch"),
    ((71, 73, 75, 77, 85, 86), "Schnee"), ((95, 96, 99), "Gewitter"),
]


def wmo_label(code: int) -> str:
    for codes, label in WMO_LABELS_DE:
        if code in codes:
            return label
    return "wechselhaft"


def fetch_weather(lat: float, lon: float, days: int = 7) -> dict:
    """7-day forecast summary. Only numbers are taken from the API; labels are ours."""
    params = {
        "latitude": lat, "longitude": lon, "timezone": "Europe/Zurich", "forecast_days": days,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
    }
    resp = requests.get(OPEN_METEO_URL, params=params, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    daily = resp.json()["daily"]
    tmax = [float(v) for v in daily["temperature_2m_max"] if v is not None]
    tmin = [float(v) for v in daily["temperature_2m_min"] if v is not None]
    rain = [float(v) for v in daily["precipitation_sum"] if v is not None]
    codes = [int(v) for v in daily["weather_code"] if v is not None]
    labels = [wmo_label(c) for c in codes]
    dominant = max(set(labels), key=labels.count) if labels else "wechselhaft"
    return {
        "days": len(codes),
        "temp_max_avg_c": round(sum(tmax) / len(tmax), 1) if tmax else None,
        "temp_min_avg_c": round(sum(tmin) / len(tmin), 1) if tmin else None,
        "precipitation_total_mm": round(sum(rain), 1),
        "wet_days": sum(1 for r in rain if r >= 1.0),
        "snow_days": labels.count("Schnee"),
        "dominant": dominant,
    }


# --------------------------------------------------------------------------- rotation

def pick_service(weights: dict[str, float], history: list[dict], window: int) -> str:
    """Weighted rotation: choose the service furthest below its target share.

    Over the last `window` posts each service should appear ~weight/total of the time.
    Deterministic, so a missed or repeated run does not skew the mix.
    """
    recent = [h.get("service") for h in history[-window:]] if window > 0 else []
    total = sum(weights.values())
    n = len(recent) + 1
    return max(weights, key=lambda s: (weights[s] / total * n - recent.count(s), weights[s]))


def pick_topic(topics: list[dict], service: str, day: dt.date, recent_topics: list[str]) -> dict:
    """Active seasonal topic for the service if possible, else an evergreen one."""
    rng = random.Random(day.toordinal())
    mine = [t for t in topics if service in t["services"]]
    fresh = [t for t in mine if t["id"] not in recent_topics]
    seasonal = [t for t in fresh if topic_active(t, day)]
    evergreen = [t for t in fresh if t.get("evergreen")]
    for pool in (seasonal, evergreen):
        if pool:
            best = max(t.get("priority", 1) for t in pool)
            return rng.choice([t for t in pool if t.get("priority", 1) == best])
    # Everything was used recently: take the one used longest ago.
    candidates = [t for t in mine if topic_active(t, day) or t.get("evergreen")] or mine
    if not candidates:
        raise ValueError(f"no topic in the calendar for service {service!r}")
    return min(candidates, key=lambda t: recent_topics.index(t["id"]) if t["id"] in recent_topics else -1)


def pick_content_type(types: list[str], history: list[dict], avoid_last: int,
                      allowed: list[str] | None = None) -> str:
    """Least recently used content type, skipping the last `avoid_last` ones."""
    pool = [t for t in types if not allowed or t in allowed] or list(types)
    used = [h.get("content_type") for h in history]
    blocked = set(used[-avoid_last:]) if avoid_last > 0 else set()
    candidates = [t for t in pool if t not in blocked] or pool

    def last_used(t: str) -> int:
        return max((i for i, u in enumerate(used) if u == t), default=-1)

    return min(candidates, key=lambda t: (last_used(t), pool.index(t)))


# --------------------------------------------------------------------------- context

@dataclass
class PostContext:
    date: str
    weekday: str
    season: str
    service_area: str
    service: str
    service_label: str
    topic_id: str
    topic_title: str
    topic_facts: list[str]
    photo_query: str
    photo_queries: list[str]
    image_scene: str
    content_type: str
    content_type_label: str
    content_type_instruction: str
    card_title: str = ""
    service_ribbon: str = ""
    service_icon: str = ""
    features: list[dict] = field(default_factory=list)
    default_highlights: list[dict] = field(default_factory=list)
    banner_fallback: dict = field(default_factory=dict)
    holidays: list[dict] = field(default_factory=list)
    weather: dict | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def build_context(day: dt.date, config: dict, topics: list[dict], history: list[dict],
                  offline: bool = False) -> PostContext:
    rot = config["rotation"]
    area = config["service_area"]
    services = config["services"]
    weights = {name: s["weight"] for name, s in services.items() if s.get("weight", 0) > 0}
    recent_topics = [h.get("topic_id") for h in history[-rot["avoid_last_topics"]:]]

    # A high-priority seasonal topic (e.g. Endreinigung before a moving date) wins over rotation.
    urgent = [t for t in topics
              if t.get("priority", 1) >= rot["priority_override"] and topic_active(t, day)
              and t["id"] not in recent_topics and any(s in weights for s in t["services"])]
    if urgent:
        topic = max(urgent, key=lambda t: t["priority"])
        sub = {s: weights[s] for s in topic["services"] if s in weights}
        service = pick_service(sub, history, rot["service_window"])
    else:
        service = pick_service(weights, history, rot["service_window"])
        topic = pick_topic(topics, service, day, recent_topics)

    ctypes = config["content_types"]
    ctype = pick_content_type(list(ctypes), history, rot["avoid_last_content_types"],
                              topic.get("content_types"))

    warnings: list[str] = []
    holidays: list[dict] = []
    weather: dict | None = None
    if not offline:
        hcfg = config.get("holidays", {})
        try:
            holidays = fetch_holidays(day, area.get("cantons") or [area["canton"]],
                                      hcfg.get("lookahead_days", 14), hcfg.get("lookbehind_days", 2),
                                      area.get("holiday_min_share", 0.5))
        except (requests.RequestException, ValueError, KeyError) as exc:
            warnings.append(f"holidays unavailable: {type(exc).__name__}")
        if abs((day - dt.date.today()).days) > 2:
            warnings.append("weather skipped: date is outside the current forecast window")
        else:
            try:
                weather = fetch_weather(area["latitude"], area["longitude"])
                if area.get("weather_place"):  # our own label, so Gemini knows where it applies
                    weather = {"ort": area["weather_place"], **weather}
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                warnings.append(f"weather unavailable: {type(exc).__name__}")
    for w in warnings:
        log.warning(w)

    return PostContext(
        date=day.isoformat(),
        weekday=WEEKDAYS_DE[day.weekday()],
        season=season_of(day),
        service_area=area.get("phrase") or f"in der {area['name']}",
        service=service,
        service_label=services[service]["label"],
        topic_id=topic["id"],
        topic_title=topic["title"],
        topic_facts=list(topic.get("facts", [])),
        photo_query=(topic.get("photo_queries") or [""])[0],
        photo_queries=list(topic.get("photo_queries", [])),
        image_scene=topic.get("image_scene", (topic.get("photo_queries") or [""])[0]),
        content_type=ctype,
        content_type_label=ctypes[ctype]["label"],
        content_type_instruction=ctypes[ctype]["instruction"],
        card_title=ctypes[ctype].get("card_title", ""),
        service_ribbon=services[service].get("ribbon", services[service]["label"]),
        service_icon=services[service].get("icon", "cleaning_services"),
        features=list(topic.get("features") or services[service].get("features", [])),
        default_highlights=list(services[service].get("highlights", [])),
        banner_fallback=dict(topic.get("banner", {})),
        holidays=holidays,
        weather=weather,
        warnings=warnings,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Print the post context for a date.")
    parser.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument("--offline", action="store_true", help="skip holiday/weather APIs")
    args = parser.parse_args()
    cfg = load_config()
    hist = load_history(BASE_DIR / cfg["rotation"]["history_file"])
    ctx = build_context(args.date, cfg, load_calendar(), hist, offline=args.offline)
    print(json.dumps(ctx.to_dict(), ensure_ascii=False, indent=2))
