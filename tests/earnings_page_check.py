import os, sys
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research_desk_page as page

T = date(2026, 11, 29)
PAYLOAD = {"stocks": {"NVDA": {"date": "2026-12-02", "mcap": 4e12}, "AAPL": {"date": "2026-12-03", "mcap": 3e12}, "MSFT": {"date": "2027-01-20", "mcap": 3e12}},
           "indices": {"ndx": [["NVDA", "Nvidia"], ["AAPL", "Apple"], ["MSFT", "Microsoft"]], "dax": [["SAP.DE", "SAP"]]}}


def setup():
    page._london_today = lambda: T
    page.cached_earnings = lambda: (PAYLOAD, "x")


def test_chip_and_list():
    setup()
    chip = page._earnings_chip("ndx")
    assert "Earnings this week: <b>2</b>" in chip and "NVDA Wed" in chip and "MSFT" not in chip
    assert "still loading" in page._earnings_chip("dax")  # 0 of 1 checked
    page.cached_earnings = lambda: ({"stocks": {"SAP.DE": {"date": "2027-02-01"}}, "indices": PAYLOAD["indices"]}, "x")
    assert "none listed" in page._earnings_chip("dax")
    page.cached_earnings = lambda: (PAYLOAD, "x")
    PAYLOAD["stocks"]["SAP.DE"] = {"date": "2027-02-01"}
    assert "none listed" in page._earnings_chip("dax")
    assert [r["symbol"] for r in page.week_earnings("ndx")] == ["NVDA", "AAPL"]


def test_chip_blank_without_file():
    setup()
    page.cached_earnings = lambda: ({}, None)
    assert page._earnings_chip("ndx") == ""


def test_watchlist_cell():
    setup()
    st = PAYLOAD["stocks"]
    assert "Wed 2 Dec" in page._watchlist_earnings_cell("NVDA", None, st)
    assert "20 Jan 2027" in page._watchlist_earnings_cell("MSFT", None, st)
    assert "Dec 2026" in page._watchlist_earnings_cell("ZZZ", "Dec 15, 2026", st)
    assert page._watchlist_earnings_cell("ZZZ", None, st) == "—"


def test_weekly_breadth_counts():
    import json
    page.cached_constituents = lambda i: {"symbols": ["UP", "DOWN", "NEW"], "names": []}
    def series(trend, n=60):
        out = []
        for k in range(n):
            c = 100 + trend * k
            out.append({"timestamp": 1700000000 + k * 604800, "c": c})
        return out
    def body(sym):
        rows = {"UP": series(1), "DOWN": series(-1), "NEW": series(1, 10)}[sym]
        return json.dumps({"chart": {"result": [{"timestamp": [r["timestamp"] for r in rows], "indicators": {"quote": [{"close": [r["c"] for r in rows], "high": [r["c"] + 1 for r in rows], "low": [r["c"] - 1 for r in rows]}]}}]}})
    getter = lambda url: body([s for s in ("UP", "DOWN", "NEW") if "/" + s + "?" in url][0])
    res = page.load_weekly_breadth("x", getter=getter)
    assert res["listed"] == 3 and res["measured"] == 2 and res["above50"] == 1 and res["new_highs"] == 1 and res["new_lows"] == 1, res


def test_health_panel_renders_and_formats():
    import fundamentals as f
    assert page._millions(361808) == "$361.8B" and page._millions(2_500_000) == "$2.50T" and page._millions(-950) == "-$950M" and page._millions(None) == "—"
    sys.path.insert(0, os.path.dirname(__file__))
    import fundamentals_check as fc
    data = f.parse_fundamentals(*fc.pages())
    page.cached_fundamentals = lambda t: data
    page._render_health_and_valuation("NVDA", {"forwardPE": 25.0}, "$")
    page.cached_fundamentals = lambda t: None
    page._render_health_and_valuation("SHEL.L", {}, "£")


def test_weekly_breadth_ignores_yahoos_extra_latest_day_bar():
    import json
    page.cached_constituents = lambda i: {"symbols": ["UP"], "names": []}
    # 54 weekly bars rising 1 a week, then Yahoo's extra bar for Friday sitting inside the last real week's range.
    rows = [(1700000000 + k * 604800, 100 + k) for k in range(54)]
    last_ts = rows[-1][0] + 4 * 86400  # same calendar week as the last real bar
    rows.append((last_ts, rows[-1][1] - 0.5))
    body = json.dumps({"chart": {"result": [{"timestamp": [r[0] for r in rows], "indicators": {"quote": [{"close": [r[1] for r in rows],
        "high": [r[1] + (3 if i < 54 else -0.2) for i, r in enumerate(rows)], "low": [r[1] - 1 if i < 54 else r[1] + 0.2 for i, r in enumerate(rows)]}]}}]}})
    res = page.load_weekly_breadth("x", getter=lambda url: body)
    assert res["new_highs"] == 1, res  # the real last week's high beats the week before; the extra bar must not hide that


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("Earnings page checks passed.")
