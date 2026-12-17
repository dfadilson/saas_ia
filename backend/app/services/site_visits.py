"""Anonymous site visit counters: traffic source classification and admin summaries.

These are platform-level marketing metrics (not tenant data). Nothing personal is handled here:
only a normalized source label, an optional campaign label and counters.
"""
import re
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

# Brazil has no daylight saving time, so a fixed UTC-3 offset matches America/Sao_Paulo
# (the database uses the real zone) without needing tzdata in the container.
BRAZIL_TZ = timezone(timedelta(hours=-3))

SITES = ("zuxoia", "cliente")
LABEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")

# Host suffix -> label. First match wins, so keep specific hosts before generic ones.
_REFERRER_LABELS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("instagram.com",), "instagram"),
    (("facebook.com", "fb.com", "fb.me"), "facebook"),
    (("whatsapp.com", "wa.me"), "whatsapp"),
    (("youtube.com", "youtu.be"), "youtube"),
    (("tiktok.com",), "tiktok"),
    (("linkedin.com", "lnkd.in"), "linkedin"),
    (("t.co", "twitter.com", "x.com"), "x"),
    (("google.", "bing.com", "duckduckgo.com", "yahoo.com"), "busca"),
)
# Utm values people commonly type for the same place.
_UTM_ALIASES = {"ig": "instagram", "insta": "instagram", "fb": "facebook", "wpp": "whatsapp", "wa": "whatsapp", "yt": "youtube", "twitter": "x"}
OWN_HOST_SUFFIX = "iadeveloper.cloud"


def clean_label(value: str | None) -> str | None:
    """Lower-case and validate a label (utm value); None when empty or not a safe label."""
    if not value:
        return None
    text = re.sub(r"[\s]+", "-", value.strip().lower())
    return text if LABEL_PATTERN.fullmatch(text) else None


def classify_source(utm_source: str | None, referrer_host: str | None) -> str:
    """UTM wins; otherwise the referrer host decides; empty/own-site referrers are direct traffic."""
    utm = clean_label(utm_source)
    if utm:
        return _UTM_ALIASES.get(utm, utm)
    host = (referrer_host or "").strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or host == OWN_HOST_SUFFIX or host.endswith("." + OWN_HOST_SUFFIX):
        return "direto"
    for suffixes, label in _REFERRER_LABELS:
        for suffix in suffixes:
            if suffix.endswith("."):  # prefix-style entry such as "google." (google.com, google.com.br)
                if ("." + suffix) in ("." + host):
                    return label
            elif host == suffix or host.endswith("." + suffix):
                return label
    return "outros"


def clean_campaign(value: str | None) -> str:
    return clean_label(value) or ""


def today_brazil(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(BRAZIL_TZ).date()


def _totals(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {"visits": sum(int(row["visits"]) for row in rows), "uniques": sum(int(row["uniques"]) for row in rows)}


def _sources(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str], dict[str, int]] = {}
    for row in rows:
        key = (str(row["site"]), str(row["source"]), str(row.get("campaign") or ""))
        bucket = grouped.setdefault(key, {"visits": 0, "uniques": 0})
        bucket["visits"] += int(row["visits"])
        bucket["uniques"] += int(row["uniques"])
    result = [{"site": site, "source": source, "campaign": campaign, **counts} for (site, source, campaign), counts in grouped.items()]
    return sorted(result, key=lambda item: (-item["visits"], item["site"], item["source"], item["campaign"]))


def summarize(rows: list[dict[str, Any]], today: date, days: int = 30) -> dict[str, Any]:
    """Totals (today / 7 / 30 days) per site, a zero-filled daily series and top sources per period."""
    first_day = today - timedelta(days=days - 1)
    in_range = [row for row in rows if first_day <= date.fromisoformat(str(row["day"])) <= today]

    def window(span: int, site: str | None = None) -> list[dict[str, Any]]:
        start = today - timedelta(days=span - 1)
        return [row for row in in_range if date.fromisoformat(str(row["day"])) >= start and (site is None or row["site"] == site)]

    sites = {site: {"today": _totals(window(1, site)), "last_7_days": _totals(window(7, site)), "last_30_days": _totals(window(30, site))} for site in SITES}

    series: list[dict[str, Any]] = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        entry: dict[str, Any] = {"day": day.isoformat()}
        for site in SITES:
            counts = _totals([row for row in in_range if row["site"] == site and date.fromisoformat(str(row["day"])) == day])
            entry[f"{site}_visits"], entry[f"{site}_uniques"] = counts["visits"], counts["uniques"]
        series.append(entry)

    return {
        "today": today.isoformat(),
        "sites": sites,
        "daily": series,
        "sources": {"today": _sources(window(1)), "last_7_days": _sources(window(7)), "last_30_days": _sources(window(30))},
    }
