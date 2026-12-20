"""Nightly breadth history: for each index, recompute about a year of daily breadth from constituent
candles and write breadth_history.json. Needs the repo requirements installed (it reuses the app's
constituent-list parsing). Recomputed in full each night, so there is no state to corrupt.
Also writes breadth_latest.json beside it: the latest and previous session per index, small enough
for the phone widget to read.
Environment: DATA_FILE.
"""
import json, os, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import breadth_history as bh
import sectors as sec

KEEP_SESSIONS = 270
KEEP_WEEKS = 150
LATEST_KEYS = ("date", "n", "above50", "highs", "lows")


def build_index(symbols, get_candles, workers=8, sector_of=None, caps=None):
    """Breadth days, plus sector_days when sector_of ({symbol: sector}) is given. Candles are fetched once per stock."""
    def one(sym):
        try:
            candles = get_candles(sym)
            return bh.daily_flags(candles), sec.daily_returns(candles)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, symbols))
    ok = [r[0] for r in results if r and r[0]]
    days = bh.aggregate(ok, len(symbols))[-KEEP_SESSIONS:]
    out = {"listed": len(symbols), "measured": len(ok), "days": days}
    if sector_of:
        returns = {sym: r[1] for sym, r in zip(symbols, results) if r and r[1]}
        sector_days = sec.build_sector_days(returns, sector_of, caps, KEEP_SESSIONS)
        if sector_days:
            out["sector_days"] = sector_days
    return out


def build_weekly(symbols, get_weekly, workers=8):
    """Weekly breadth history from weekly candles: [{'date','n','above50','highs','lows'}], last KEEP_WEEKS weeks."""
    def one(sym):
        try:
            return bh.daily_flags(get_weekly(sym))
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, symbols))
    ok = [r for r in results if r]
    if len(ok) * 2 < len(symbols):
        return None
    return bh.aggregate(ok, len(symbols))[-KEEP_WEEKS:]


def run(data, indices, get_symbols, get_candles, get_weekly=None, get_sectors=None, caps=None):
    """indices: [ids]. Keeps the previous result for an index when this run measured under half of it."""
    out = data.setdefault("indices", {})
    for i in indices:
        symbols = get_symbols(i)
        if not symbols:
            continue
        res = build_index(symbols, get_candles, sector_of=get_sectors(i) if get_sectors else None, caps=caps)
        if res["measured"] * 2 >= res["listed"] and res["days"]:
            if "sector_days" not in res and (out.get(i) or {}).get("sector_days"):
                res["sector_days"] = out[i]["sector_days"]  # keep yesterday's sector history if today's could not be built
            out[i] = res
        if get_weekly is not None and i in out:
            weeks = build_weekly(symbols, get_weekly)
            if weeks:
                out[i]["weekly_days"] = weeks
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return data


def latest_summary(data):
    """The latest and previous breadth session per index: {'generated_at', 'indices': {id: {...}}}.

    Counts only, as in the history: n is how many constituents were measured that session, listed how
    many the index has. 'prev' is None when there is only one session.
    """
    out = {"generated_at": data.get("generated_at"), "indices": {}}
    for i, v in (data.get("indices") or {}).items():
        days = (v or {}).get("days") or []
        if not days:
            continue
        last, prev = days[-1], (days[-2] if len(days) > 1 else None)
        row = {"listed": v.get("listed")}
        row.update({k: last.get(k) for k in LATEST_KEYS})
        row["prev"] = {k: prev.get(k) for k in LATEST_KEYS} if prev else None
        row["risk"] = risk_reads(v.get("sector_days") or [])
        out["indices"][i] = row
    return out


def risk_reads(sector_days, week=5):
    """Risk-on / risk-off for the last session and the last ``week`` sessions, from the daily sector history.

    The same sectors.steer rule as the desk's cards. The week move compounds each sector's daily moves. Returns
    {'day': {'label','short','date'}, 'week': {...}} with a window left out when steer has too little data.
    """
    if not sector_days:
        return {}
    last = sector_days[-1]
    recent = sector_days[-week:]
    rows = []
    for name in sec.SECTORS:
        day = (last.get("s") or {}).get(name)
        moves = [(d.get("s") or {}).get(name) for d in recent]
        wk = None
        if all(m for m in moves):
            growth = 1.0
            for m in moves:
                growth *= 1 + m[0] / 100
            wk = (growth - 1) * 100
        if day or wk is not None:
            rows.append({"sector": name, "day": day[0] if day else None, "week": wk})
    out = {}
    for key in ("day", "week"):
        read = sec.steer(rows, key)
        if read:
            out[key] = {"label": read["label"], "short": read["short"], "date": last.get("date")}
    return out


def main():
    import research_desk_page as page
    from research_desk_quotes import fetch_candles, fetch_text

    cons = {}

    def constituents(i):
        if i not in cons:
            src = page.BREADTH_SOURCES.get(i)
            try:
                cons[i] = page.cached_constituents.__wrapped__(i) if src else {}
            except Exception:
                cons[i] = {}
        return cons[i]

    def get_symbols(i):
        return constituents(i).get("symbols") or []

    def get_sectors(i):
        c = constituents(i)
        return {s: sector for s, sector in zip(c.get("symbols") or [], c.get("sectors") or []) if sector}

    import earnings_dates
    payload, _ = earnings_dates.read_remote()
    caps = {k: (v or {}).get("mcap") for k, v in (payload.get("stocks") or {}).items()}

    path = os.environ.get("DATA_FILE", "breadth_history.json")
    data = json.load(open(path)) if os.path.exists(path) else {}
    run(data, [m["id"] for m in page.MACRO_INDICES], get_symbols, lambda s: fetch_candles(s, interval="1d", span="2y"),
        lambda s: bh.merge_same_week(fetch_candles(s, interval="1wk", span="5y")), get_sectors, caps)
    json.dump(data, open(path, "w"), separators=(",", ":"))
    latest_path = os.path.join(os.path.dirname(path) or ".", "breadth_latest.json")
    json.dump(latest_summary(data), open(latest_path, "w"), separators=(",", ":"))
    print({k: (v["measured"], v["listed"], len(v["days"])) for k, v in data.get("indices", {}).items()})


if __name__ == "__main__":
    main()
