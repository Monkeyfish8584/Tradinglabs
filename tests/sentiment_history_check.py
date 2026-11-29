import os, sys
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import sentiment_history as sh
import sentiment_nightly as sn

TODAY = date(2026, 11, 29)


def rss(*titles):
    return "<rss><channel>" + "".join(f"<item><title><![CDATA[{t} - Reuters]]></title></item>" for t in titles) + "</channel></rss>"


GOOD = rss("Stocks surge on strong earnings", "Shares rally as profits beat", "Record gains lift index", "Bullish outlook as growth accelerates")


def test_parse_titles_strips_publisher_dedupes_and_limits():
    t = sh.parse_titles(rss("A big rally", "A big rally", "Second headline"), limit=5)
    assert t == ["A big rally", "Second headline"]
    assert len(sh.parse_titles(rss(*[f"h{i}" for i in range(50)]), limit=10)) == 10


def test_week_windows_are_contiguous_and_newest_first():
    w = sh.week_windows(TODAY, 3)
    assert w[0] == ("2026-11-22", "2026-11-29") and w[1] == ("2026-11-15", "2026-11-22") and len(w) == 3
    assert "after%3A2026-11-22" in sh.rss_url("DAX", after="2026-11-22", before="2026-11-29")


def test_merge_prefers_this_apps_own_day_and_smooth_ranges():
    m = sh.merge_history({"2026-11-01": {"news": 1}, "2026-11-02": {"news": 2}}, {"2026-11-02": {"news": 9}})
    assert m["2026-11-01"]["news"] == 1 and m["2026-11-02"]["news"] == 9
    s = sh.smooth([{"date": "2026-01-01", "combined": 10.0}, {"date": "2026-01-08", "combined": 30.0}, {"date": "2026-03-01", "combined": -10.0}], days=28)
    assert s[1]["avg"] == 20.0 and s[1]["low"] == 10.0 and s[1]["high"] == 30.0
    assert s[2]["avg"] == -10.0  # earlier points are outside the 28-day window


def test_subjects_use_the_apps_queries_and_include_watchlist_names():
    subs = sn.subjects({"tickers": ["NVDA", "USAR"], "names": {"NVDA": "NVIDIA Corporation"}})
    assert subs[0] == ("dax", "DAX Germany 40 market news", "DAX")
    assert ("NVDA", "NVDA NVIDIA Corporation stock", "$NVDA") in subs and ("USAR", "USAR stock", "$USAR") in subs


def test_run_scores_today_backfills_weekly_and_resumes():
    seen = []

    def get(url):
        seen.append(url)
        return GOOD

    data = {}
    stalled = sn.run(data, TODAY, [("dax", "DAX market", "DAX")], get=get, bluesky=lambda q: {"posts": []}, max_backfill=3, weeks=6, sleep=0)
    assert not stalled
    days = data["subjects"]["dax"]
    assert days["2026-11-29"]["news_n"] >= 3 and days["2026-11-29"]["news"] > 0
    assert sorted(d for d in days if days[d].get("backfill")) == ["2026-11-22", "2026-11-29"] or len([d for d in days if days[d].get("backfill")]) >= 2
    assert data["backfill"]["dax"] == "2026-11-08"  # 3 weeks filled, newest first
    sn.run(data, TODAY, [("dax", "DAX market", "DAX")], get=get, bluesky=lambda q: {"posts": []}, max_backfill=10, weeks=6, sleep=0)
    assert data["backfill"]["dax"] == "2026-10-18"  # resumed from where it stopped, 6 weeks in all
    before = dict(data["subjects"]["dax"])
    sn.run(data, TODAY, [("dax", "DAX market", "DAX")], get=get, bluesky=lambda q: {"posts": []}, max_backfill=10, weeks=6, sleep=0)
    assert data["subjects"]["dax"] == before  # nothing more to fill; nothing changes


def test_run_stops_after_repeated_failures_and_keeps_what_it_has():
    def get(url):
        raise OSError("refused")

    data = {}
    stalled = sn.run(data, TODAY, [("a", "A", "A"), ("b", "B", "B"), ("c", "C", "C"), ("d", "D", "D")], get=get, bluesky=lambda q: {"posts": []}, weeks=4, sleep=0)
    assert stalled and data["backfill"] == {}  # nothing was filled, so tomorrow starts from the top
    assert data["generated_at"]


def test_thin_weeks_are_not_turned_into_numbers():
    def get(url):
        return rss("Only one headline")

    data = {}
    sn.run(data, TODAY, [("dax", "DAX", "DAX")], get=get, bluesky=lambda q: {"posts": []}, max_backfill=2, weeks=2, sleep=0)
    assert not [d for d, v in data["subjects"]["dax"].items() if v.get("backfill")]  # no weekly points from one headline


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Sentiment history checks passed.")
