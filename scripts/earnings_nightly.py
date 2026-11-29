"""Nightly next-earnings dates for every index constituent plus the watchlist. Reads Stock Analysis statistics pages
(politely, a few at a time), keeps the old value when a fetch fails, and only refetches stocks whose date is missing,
past, or checked 7+ days ago. Environment: DATA_FILE, WATCHLIST_FILE (optional watchlist.json).
"""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import earnings_dates as ed


def run(data, symbols, fetch_stats, today=None, workers=2, delay=1.0, retries=3, backoff=8, errors=None):
    """fetch_stats(symbol) -> {'earningsDate': text, 'marketCap': n}. Updates data['stocks'] in place."""
    today = today or date.today()
    stocks = data.setdefault("stocks", {})
    todo = [s for s in symbols if ed.needs_refresh(stocks.get(s), today)]

    def one(sym):
        time.sleep(delay)
        for attempt in range(retries):
            try:
                return sym, fetch_stats(sym)
            except Exception as exc:
                if errors is not None:
                    errors[str(exc)[:60]] = errors.get(str(exc)[:60], 0) + 1
                time.sleep(backoff * (attempt + 1))
        return sym, None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for sym, st in pool.map(one, todo):
            if st is None:
                continue  # keep what we had; retried next run
            old = stocks.get(sym) or {}
            stocks[sym] = {"date": ed.parse_date(st.get("earningsDate"), today), "mcap": st.get("marketCap") or old.get("mcap"), "checked": today.isoformat()}
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return len(todo)


def main():
    import research_desk_page as page
    from research_desk_quotes import _equity_base, fetch_text, parse_statistics_html

    path = os.environ.get("DATA_FILE", "earnings.json")
    data = json.load(open(path)) if os.path.exists(path) else {}
    symbols = []
    for item in page.MACRO_INDICES:
        src = page.BREADTH_SOURCES.get(item["id"])
        try:
            html_body = fetch_text(src["url"]) if src else ""
            syms = page.constituent_symbols(html_body, item["id"]) if src else []
            names = page.constituent_names(html_body, item["id"]) if src else []
            if syms:
                data.setdefault("indices", {})[item["id"]] = [[s, names[i] if i < len(names) else ""] for i, s in enumerate(syms)]
        except Exception as exc:
            print("constituents failed", item["id"], type(exc).__name__)
        symbols += [s for s, _ in (data.get("indices") or {}).get(item["id"], [])]
    wl = os.environ.get("WATCHLIST_FILE")
    if wl and os.path.exists(wl):
        try:
            symbols += [str(t).upper() for t in json.load(open(wl)).get("tickers", [])]
        except Exception:
            pass
    symbols = list(dict.fromkeys(symbols))

    def fetch_stats(sym):
        return parse_statistics_html(fetch_text(_equity_base(sym) + "/statistics/"))

    errors = {}
    n = run(data, symbols, fetch_stats, errors=errors)
    print("fetch errors:", errors)
    json.dump(data, open(path, "w"), separators=(",", ":"))
    dated = sum(1 for v in data["stocks"].values() if v.get("date"))
    print({"symbols": len(symbols), "fetched": n, "with_date": dated})


if __name__ == "__main__":
    main()
