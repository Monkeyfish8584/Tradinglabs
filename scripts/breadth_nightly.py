"""Nightly breadth history: for each index, recompute about a year of daily breadth from constituent
candles and write breadth_history.json. Needs the repo requirements installed (it reuses the app's
constituent-list parsing). Recomputed in full each night, so there is no state to corrupt.
Environment: DATA_FILE.
"""
import json, os, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import breadth_history as bh

KEEP_SESSIONS = 270


def build_index(symbols, get_candles, workers=8):
    def one(sym):
        try:
            return bh.daily_flags(get_candles(sym))
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, symbols))
    ok = [r for r in results if r]
    days = bh.aggregate(ok, len(symbols))[-KEEP_SESSIONS:]
    return {"listed": len(symbols), "measured": len(ok), "days": days}


def run(data, indices, get_symbols, get_candles):
    """indices: [ids]. Keeps the previous result for an index when this run measured under half of it."""
    out = data.setdefault("indices", {})
    for i in indices:
        symbols = get_symbols(i)
        if not symbols:
            continue
        res = build_index(symbols, get_candles)
        if res["measured"] * 2 >= res["listed"] and res["days"]:
            out[i] = res
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return data


def main():
    import research_desk_page as page
    from research_desk_quotes import fetch_candles, fetch_text

    def get_symbols(i):
        src = page.BREADTH_SOURCES.get(i)
        try:
            return page.constituent_symbols(fetch_text(src["url"]), i) if src else []
        except Exception:
            return []

    path = os.environ.get("DATA_FILE", "breadth_history.json")
    data = json.load(open(path)) if os.path.exists(path) else {}
    run(data, [m["id"] for m in page.MACRO_INDICES], get_symbols, lambda s: fetch_candles(s, interval="1d", span="2y"))
    json.dump(data, open(path, "w"), separators=(",", ":"))
    print({k: (v["measured"], v["listed"], len(v["days"])) for k, v in data.get("indices", {}).items()})


if __name__ == "__main__":
    main()
