import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import breadth_history as bh
import breadth_nightly as bn


def candles(closes, start=1):
    return [{"date": f"2026-{(start + i) // 28 + 1:02d}-{(start + i) % 28 + 1:02d}", "close": c, "high": c + 1, "low": c - 1} for i, c in enumerate(closes)]


def test_daily_flags_need_fifty_closes_and_compare_with_the_previous_session():
    rising = candles([float(i) for i in range(60)])
    f = bh.daily_flags(rising)
    assert len(f) == 11 and all(x["above50"] and x["new_high"] and not x["new_low"] for x in f)
    falling = bh.daily_flags(candles([100.0 - i for i in range(60)]))
    assert all(not x["above50"] and x["new_low"] and not x["new_high"] for x in falling)
    assert bh.daily_flags(candles([1.0] * 49)) == []


def test_aggregate_counts_per_day_and_drops_thin_days():
    a = [{"date": "d1", "above50": True, "new_high": True, "new_low": False}, {"date": "d2", "above50": True, "new_high": False, "new_low": False}]
    b = [{"date": "d1", "above50": False, "new_high": False, "new_low": True}]
    days = bh.aggregate([a, b], listed=2)
    assert days[0] == {"date": "d1", "n": 2, "above50": 1, "highs": 1, "lows": 1}
    assert [d["date"] for d in days] == ["d1", "d2"]  # d2 measured 1 of 2 = exactly half, kept
    assert [d["date"] for d in bh.aggregate([a, b], listed=3)] == ["d1"]  # d2 is 1 of 3, thin, dropped
    assert bh.percent_series(days, "above50")[0]["value"] == 50.0


def test_steer_compares_recent_average_with_a_month_earlier():
    up = [{"date": str(i), "value": 40.0 + i} for i in range(40)]
    s = bh.steer(up)
    assert s["label"] == "Rising" and round(s["change"]) == 20
    flat = [{"date": str(i), "value": 50.0} for i in range(40)]
    assert bh.steer(flat)["label"] == "Steady"
    down = [{"date": str(i), "value": 80.0 - i} for i in range(40)]
    assert bh.steer(down)["label"] == "Falling"
    assert bh.steer(up[:10]) is None


def test_nightly_keeps_the_previous_result_when_too_few_constituents_measured():
    good = [{"date": f"2026-01-{d:02d}", "close": float(d), "high": d + 1.0, "low": d - 1.0} for d in range(1, 60)]

    def get(sym):
        if sym == "BAD":
            raise OSError("no data")
        return [dict(c, date=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}") for i, c in enumerate(good)]

    data = {}
    bn.run(data, ["x"], lambda i: ["A", "B", "C"], get)
    assert data["indices"]["x"]["measured"] == 3 and data["indices"]["x"]["days"]
    before = data["indices"]["x"]
    bn.run(data, ["x"], lambda i: ["BAD", "BAD", "A"], get)  # only 1 of 3 measured: keep what we had
    assert data["indices"]["x"] == before


def test_nightly_adds_weekly_history_and_skips_it_when_thin():
    weekly = [{"date": f"2025-{(i // 4) + 1:02d}-{(i % 4) * 7 + 1:02d}", "close": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i} for i in range(60)]
    daily = [dict(c) for c in weekly]

    def wk(sym):
        if sym == "BAD":
            raise OSError("no data")
        return weekly

    data = {}
    bn.run(data, ["x"], lambda i: ["A", "B", "C"], lambda s: daily, wk)
    weeks = data["indices"]["x"]["weekly_days"]
    assert weeks and weeks[-1]["n"] == 3 and weeks[-1]["above50"] == 3
    data = {}
    bn.run(data, ["x"], lambda i: ["BAD", "BAD", "A"], lambda s: daily, wk)  # weekly thin: no weekly key
    assert "weekly_days" not in data["indices"]["x"]
    data = {}
    bn.run(data, ["x"], lambda i: ["A", "B", "C"], lambda s: daily)  # no weekly getter: unchanged shape
    assert "weekly_days" not in data["indices"]["x"]


def test_merge_same_week_folds_yahoos_extra_latest_day_bar():
    weekly = [
        {"date": "2026-12-07", "close": 100.0, "high": 105.0, "low": 95.0},
        {"date": "2026-12-14", "close": 101.0, "high": 110.0, "low": 96.0},   # the real weekly bar
        {"date": "2026-12-18", "close": 103.0, "high": 104.0, "low": 100.0},  # extra bar for Friday, same week
    ]
    merged = bh.merge_same_week(weekly)
    assert [c["date"] for c in merged] == ["2026-12-07", "2026-12-14"]
    assert merged[1]["high"] == 110.0 and merged[1]["low"] == 96.0 and merged[1]["close"] == 103.0
    assert weekly[1]["close"] == 101.0  # input untouched
    # Before: the extra bar sat inside the week's range, so 0 new highs and 0 new lows. After: compared with last week.
    flags = bh.daily_flags([{"date": f"2026-{(i // 4) + 1:02d}-{(i % 4) * 7 + 1:02d}", "close": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i} for i in range(60)])
    assert flags
    assert bh.merge_same_week([]) == [] and len(bh.merge_same_week(weekly[:2])) == 2
    odd = [{"close": 1.0}, {"date": "bad", "close": 2.0}]
    assert len(bh.merge_same_week(odd)) == 2  # unreadable dates pass through


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Breadth history checks passed.")
