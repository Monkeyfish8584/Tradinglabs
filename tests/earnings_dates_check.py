import os, sys, json
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import earnings_dates as ed
import earnings_nightly as en

T = date(2026, 11, 29)


def test_parse():
    assert ed.parse_date("Dec 3, 2026") == "2026-12-03"
    assert ed.parse_date("Dec 3, 2026 (est.)") == "2026-12-03"
    assert ed.parse_date("Feb 25, 2027") == "2027-02-25"
    assert ed.parse_date("Jan 5", T) == "2027-01-05"
    assert ed.parse_date("Dec 3 - Dec 8, 2026") == "2026-12-03"
    assert ed.parse_date("n/a") is None and ed.parse_date(None) is None and ed.parse_date("Feb 31, 2026") is None


def test_window_matches_red_folder_week():
    assert ed.in_window("2026-11-29", T) and ed.in_window("2026-12-06", T)
    assert not ed.in_window("2026-12-07", T) and not ed.in_window("2026-11-28", T) and not ed.in_window(None, T)


def test_upcoming_sorted_and_labels():
    stocks = {"A": {"date": "2026-12-02", "mcap": 5}, "B": {"date": "2026-12-02", "mcap": 50}, "C": {"date": "2026-12-01"}, "D": {"date": "2027-01-01"}}
    rows = ed.upcoming(["A", "B", "C", "D", "E"], stocks, T, names=["a", "b", "c", "d", "e"])
    assert [r["symbol"] for r in rows] == ["C", "B", "A"]
    assert ed.day_label("2026-11-29", T) == "Today" and ed.day_label("2026-11-30", T) == "Tomorrow" and ed.day_label("2026-12-02", T) == "Wed 2 Dec"


def test_needs_refresh():
    assert ed.needs_refresh(None, T)
    assert not ed.needs_refresh({"date": "2026-12-10", "checked": "2026-11-28"}, T)
    assert ed.needs_refresh({"date": "2026-11-20", "checked": "2026-11-28"}, T)
    assert ed.needs_refresh({"date": "2026-12-10", "checked": "2026-11-20"}, T)


def test_run_keeps_old_on_failure_and_skips_fresh():
    data = {"stocks": {"OLD": {"date": "2026-12-10", "mcap": 1, "checked": "2026-11-28"}, "BAD": {"date": "2026-11-25", "mcap": 7, "checked": "2026-11-01"}}}
    calls = []

    def fetch(sym):
        calls.append(sym)
        if sym == "BAD":
            raise RuntimeError("blocked")
        return {"earningsDate": "Dec 3, 2026", "marketCap": 100}

    en.run(data, ["OLD", "BAD", "NEW"], fetch, today=T, delay=0, backoff=0)
    assert sorted(set(calls)) == ["BAD", "NEW"] and calls.count("BAD") == 3
    assert data["stocks"]["BAD"]["date"] == "2026-11-25" and data["stocks"]["NEW"] == {"date": "2026-12-03", "mcap": 100, "checked": "2026-11-29"}


def test_read_remote_bad():
    class Boom:
        def __call__(self, *a, **k): raise OSError()
    assert ed.read_remote(opener=Boom()) == ({}, None)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("Earnings checks passed.")
