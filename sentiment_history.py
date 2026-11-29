"""52-week sentiment history: headline scoring by time window, merging, and smoothing.

Pure functions plus one fetch helper. No Streamlit. Scores use the same keyword method as the live
card (macro_desk_insights.score_texts), so old and new points are comparable.
"""
import html
import re
import urllib.parse
import urllib.request
from datetime import date, timedelta

from macro_desk_insights import score_texts

UA = "Mozilla/5.0 (compatible; tradinglabs-sentiment/0.1; personal research; github.com/Monkeyfish8584/tradinglabs)"
MIN_ITEMS = 3


def parse_titles(xml_text, limit=40):
    """Distinct headline titles from a Google News RSS body, with the ' - Publisher' tail removed."""
    seen, out = set(), []
    for m in re.finditer(r"<item\b[^>]*>([\s\S]*?)</item>", xml_text or "", flags=re.I):
        t = re.search(r"<title>([\s\S]*?)</title>", m.group(1), flags=re.I)
        if not t:
            continue
        title = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))).strip()
        title = re.sub(r"\s+-\s+[^-]{2,40}$", "", title)
        key = title.lower()
        if title and key not in seen:
            seen.add(key)
            out.append(title)
        if len(out) >= limit:
            break
    return out


def rss_url(query, after=None, before=None, recent=None):
    q = query
    if after:
        q += f" after:{after}"
    if before:
        q += f" before:{before}"
    if recent:
        q += f" when:{recent}"
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=en-GB&gl=GB&ceid=GB:en"


def fetch_url(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def score_window(query, after, before, get=fetch_url):
    """{'news','news_n'} for headlines in [after, before). Raises on a failed request."""
    titles = parse_titles(get(rss_url(query, after=after, before=before)))
    s = score_texts(titles)
    return {"news": s["score"], "news_n": s["count"]}


def week_windows(today, weeks=52):
    """(start, end) ISO date pairs, newest first, each 7 days, ending before today."""
    out = []
    end = today
    for _ in range(weeks):
        start = end - timedelta(days=7)
        out.append((start.isoformat(), end.isoformat()))
        end = start
    return out


def merge_history(remote, local):
    """Saved history over the job's: a day this app scored itself wins over the job's entry."""
    merged = dict(remote or {})
    for k, v in (local or {}).items():
        merged[k] = v
    return merged


def smooth(series, days=28):
    """Trailing average and range over ``days`` for [{'date','combined'}] sorted by date."""
    out = []
    for i, p in enumerate(series):
        end = date.fromisoformat(p["date"])
        win = [q["combined"] for q in series[: i + 1] if (end - date.fromisoformat(q["date"])).days < days]
        out.append({"date": p["date"], "avg": sum(win) / len(win), "low": min(win), "high": max(win)})
    return out
