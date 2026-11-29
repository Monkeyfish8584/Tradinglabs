"""Next-earnings dates: parsing, the saved file the nightly job writes, and the week-ahead window.

The window follows the red-folder calendar: today and the next 7 days (London date).
"""
import json
import re
from datetime import date, datetime, timedelta

DATA_URL = "https://raw.githubusercontent.com/Monkeyfish8584/tradinglabs/earnings-data/earnings.json"
WINDOW_DAYS = 7
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(text, today=None):
    """ISO date from text like 'Dec 3, 2026' or 'Dec 3, 2026 (est.)'; None when unreadable.

    Ranges ('Dec 3 - Dec 8, 2026') use the first day. A bare 'Dec 3' takes the next such date on or after today.
    """
    if not text:
        return None
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:\s*[-–]\s*[A-Za-z]*\.?\s*\d{1,2})?(?:,?\s+(\d{4}))?", str(text))
    if not m or m.group(1).lower() not in MONTHS:
        return None
    month, day = MONTHS[m.group(1).lower()], int(m.group(2))
    try:
        if m.group(3):
            return date(int(m.group(3)), month, day).isoformat()
        base = today or date.today()
        d = date(base.year, month, day)
        if d < base:
            d = date(base.year + 1, month, day)
        return d.isoformat()
    except ValueError:
        return None


def needs_refresh(entry, today, max_age_days=7):
    """Refetch when never checked, the saved date has passed, or the check is older than max_age_days."""
    if not entry or not entry.get("checked"):
        return True
    if entry.get("date") and entry["date"] < today.isoformat():
        return True
    try:
        return (today - date.fromisoformat(entry["checked"])).days >= max_age_days
    except ValueError:
        return True


def in_window(iso, today, days=WINDOW_DAYS):
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return False
    return today <= d <= today + timedelta(days=days)


def days_away(iso, today):
    try:
        return (date.fromisoformat(iso) - today).days
    except (TypeError, ValueError):
        return None


def upcoming(symbols, stocks, today, days=WINDOW_DAYS, names=None):
    """[{symbol, name, date, days, mcap}] for symbols reporting within the window, soonest first, biggest first on a day."""
    out = []
    for i, sym in enumerate(symbols):
        e = (stocks or {}).get(sym) or {}
        if in_window(e.get("date"), today, days):
            name = names[i] if names and i < len(names) else ""
            out.append({"symbol": sym, "name": name, "date": e["date"], "days": days_away(e["date"], today), "mcap": e.get("mcap") or 0})
    out.sort(key=lambda r: (r["date"], -r["mcap"], r["symbol"]))
    return out


def day_label(iso, today):
    n = days_away(iso, today)
    if n == 0:
        return "Today"
    if n == 1:
        return "Tomorrow"
    return date.fromisoformat(iso).strftime("%a %-d %b")


def read_remote(url=DATA_URL, timeout=5, opener=None):
    """(payload, generated_at) from the saved file, or ({}, None). payload has 'stocks' and 'indices'."""
    import urllib.request

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "tradinglabs-macro-desk"})
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if not isinstance(data.get("stocks"), dict):
            return {}, None
        return data, data.get("generated_at")
    except Exception:
        return {}, None
