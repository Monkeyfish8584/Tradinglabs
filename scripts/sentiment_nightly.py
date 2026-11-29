"""Nightly sentiment job: score today's headlines and Bluesky posts for the five indices and the
watchlist, and backfill about 52 weeks of weekly news scores. Writes sentiment_history.json.

Resumable: each subject remembers how far back it has been filled. Stops the backfill on repeated
failures (Google may refuse GitHub's servers) and carries on the next night.
Environment: DATA_FILE, WATCHLIST_FILE, MAX_BACKFILL (default 400 requests), WEEKS (default 52).
"""
import json, os, sys, time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import sentiment_history as sh
from macro_desk_insights import fetch_bluesky_posts, score_texts

INDICES = [("dax", "DAX", "Germany 40"), ("uk100", "UK100", "FTSE 100"), ("ndx", "US100", "Nasdaq 100"),
           ("dow", "US30", "Dow Jones 30"), ("spx", "US500", "S&P 500")]
KEEP_DAYS = 400


def subjects(watchlist):
    """[(key, news_query, social_query)] using the same queries as the app's sentiment card."""
    out = [(i, f"{label} {name} market news", label) for i, label, name in INDICES]
    names = (watchlist or {}).get("names") or {}
    for t in (watchlist or {}).get("tickers") or []:
        out.append((t, f"{t} {names.get(t, '')} stock".replace("  ", " "), "$" + t))
    return out


def run(data, today, subs, get=sh.fetch_url, bluesky=fetch_bluesky_posts, max_backfill=400, weeks=52, sleep=1.5):
    subj = data.setdefault("subjects", {})
    state = data.setdefault("backfill", {})
    used, failures = 0, 0
    for key, news_q, social_q in subs:
        days = subj.setdefault(key, {})
        # today's live score
        try:
            time.sleep(sleep)
            titles = sh.parse_titles(get(sh.rss_url(news_q, recent="2d")))
        except Exception:
            titles = []
        try:
            posts = [p["text"] for p in (bluesky(social_q).get("posts") or [])]
        except Exception:
            posts = []
        news, social = score_texts(titles), score_texts(posts)
        if news["count"] or social["count"]:
            days[today.isoformat()] = {"news": news["score"], "news_n": news["count"],
                                       "social": social["score"], "social_n": social["count"]}
        # backfill weekly points, newest to oldest
        done_to = state.get(key)  # earliest window start already filled
        for start, end in sh.week_windows(today, weeks):
            if done_to and start >= done_to:
                continue
            if used >= max_backfill or failures >= 3:
                break
            used += 1
            try:
                time.sleep(sleep)
                res = sh.score_window(news_q, start, end, get)
                failures = 0
            except Exception:
                failures += 1
                break
            if res["news_n"] >= sh.MIN_ITEMS:
                days.setdefault(end, {"news": res["news"], "news_n": res["news_n"], "social": None, "social_n": 0, "backfill": True})
            state[key] = start
        cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
        for d in [d for d in days if d < cutoff]:
            days.pop(d)
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data["requests_used"] = used
    return failures >= 3


def main():
    path = os.environ.get("DATA_FILE", "sentiment_history.json")
    data = json.load(open(path)) if os.path.exists(path) else {}
    wl_path = os.environ.get("WATCHLIST_FILE", "")
    watchlist = json.load(open(wl_path)) if wl_path and os.path.exists(wl_path) else {}
    stalled = run(data, datetime.now(timezone.utc).date(), subjects(watchlist),
                  max_backfill=int(os.environ.get("MAX_BACKFILL", "400")), weeks=int(os.environ.get("WEEKS", "52")))
    json.dump(data, open(path, "w"), separators=(",", ":"))
    print({k: len(v) for k, v in data.get("subjects", {}).items()}, "requests", data.get("requests_used"),
          "STALLED (backfill will resume tomorrow)" if stalled else "ok")


if __name__ == "__main__":
    main()
