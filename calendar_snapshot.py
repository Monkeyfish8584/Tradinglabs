"""Saved copy of the red-folder calendar, so the page still has events when Forex Factory refuses a download.
Pure functions, no Streamlit. A scheduled job writes calendar.json; the page reads it as a fallback.
"""
import json
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone

DATA_URL = "https://raw.githubusercontent.com/Monkeyfish8584/tradinglabs/calendar-data/calendar.json"
KEEP_PAST_DAYS = 8


def _key(event):
    return (event["date"].isoformat(), event["country"], event["title"])


def serialize(events):
    out = []
    for e in events:
        out.append({"title": e["title"], "country": e["country"], "date": e["date"].isoformat(), "impact": e.get("impact", "High"),
                    "forecast": e.get("forecast", ""), "previous": e.get("previous", ""), "actual": e.get("actual", "")})
    return out


def deserialize(items):
    """Events with aware datetimes. Anything unreadable is skipped."""
    out = []
    for item in items or []:
        try:
            when = datetime.fromisoformat(str(item["date"]))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            out.append({"title": str(item["title"]), "country": str(item["country"]).upper(), "date": when, "impact": item.get("impact") if item.get("impact") in ("High", "Medium") else "High",
                        "forecast": str(item.get("forecast") or ""), "previous": str(item.get("previous") or ""), "actual": str(item.get("actual") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def merge(old, new, now, keep_past_days=KEEP_PAST_DAYS):
    """Newer copies replace older ones for the same event (so 'actual' fills in); events older than keep_past_days are dropped."""
    cut = now - timedelta(days=keep_past_days)
    by = {_key(e): e for e in old if e["date"] >= cut}
    for e in new:
        by[_key(e)] = e
    return sorted(by.values(), key=lambda e: e["date"])


def window(events, now, days=7):
    end = now + timedelta(days=days)
    start = now.astimezone(ZoneInfo("Europe/London")).replace(hour=0, minute=0, second=0, microsecond=0)  # today's earlier releases stay
    return [e for e in events if start <= e["date"] <= end]


def fill_from_saved(live, saved_events, saved_at, now):
    """Live result topped up from the saved copy when a feed was refused. A complete live result is returned unchanged."""
    if live.get("available") and not live.get("partial") and not live.get("stale"):
        return live
    if not saved_events:
        return live
    seen = {_key(e) for e in live.get("events", [])}
    extra = [e for e in window(saved_events, now) if _key(e) not in seen]
    events = sorted(list(live.get("events", [])) + extra, key=lambda e: e["date"])
    return {"events": events, "available": True, "partial": False, "stale": True, "saved_at": saved_at}


def read_remote(url=DATA_URL, timeout=5, opener=None):
    """(events, generated_at) from the saved file, or ([], None) when it cannot be read."""
    import urllib.request

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "tradinglabs-macro-desk"})
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        return deserialize(data.get("events")), data.get("generated_at")
    except Exception:
        return [], None
