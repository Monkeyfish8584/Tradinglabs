import os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import calendar_snapshot as cs
import calendar_nightly as cn

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def ev(title, days, country="USD", actual=""):
    return {"title": title, "country": country, "date": NOW + timedelta(days=days), "impact": "High", "forecast": "", "previous": "", "actual": actual}


def test_round_trip_and_skip_bad_rows():
    items = cs.serialize([ev("NFP", 5)])
    assert cs.deserialize(items)[0]["title"] == "NFP" and cs.deserialize(items)[0]["date"] == NOW + timedelta(days=5)
    assert cs.deserialize([{"title": "x"}, {"date": "nope", "title": "t", "country": "USD"}, None]) == []


def test_merge_replaces_same_event_and_drops_old_ones():
    old = [ev("CPI", 2), ev("Ancient", -20)]
    new = [ev("CPI", 2, actual="3.1%"), ev("GDP", 3)]
    merged = cs.merge(old, new, NOW)
    assert [e["title"] for e in merged] == ["CPI", "GDP"] and merged[0]["actual"] == "3.1%"


def test_fill_from_saved_only_when_live_is_incomplete():
    complete = {"events": [ev("A", 1)], "available": True, "partial": False, "stale": False}
    assert cs.fill_from_saved(complete, [ev("B", 2)], "t", NOW) is complete
    partial = {"events": [ev("A", 1)], "available": True, "partial": True, "stale": False}
    out = cs.fill_from_saved(partial, [ev("A", 1), ev("B", 6), ev("Far", 30)], "2026-11-29T10:00:00+00:00", NOW)
    assert [e["title"] for e in out["events"]] == ["A", "B"] and out["saved_at"] and out["available"] and not out["partial"]
    down = {"events": [], "available": False, "partial": False, "stale": False}
    assert cs.fill_from_saved(down, [ev("B", 2)], "t", NOW)["available"] is True
    assert cs.fill_from_saved(down, [], None, NOW) is down


def test_read_remote_never_raises():
    class Boom:
        def __call__(self, *a, **k):
            raise OSError("down")
    assert cs.read_remote(opener=Boom()) == ([], None)


def test_job_keeps_saved_events_when_every_feed_fails():
    data = {"events": cs.serialize([ev("CPI", 2)])}
    cn.run(data, lambda: [], NOW)
    assert [e["title"] for e in cs.deserialize(data["events"])] == ["CPI"]
    cn.run(data, lambda: [[ev("GDP", 3)]], NOW)
    assert [e["title"] for e in cs.deserialize(data["events"])] == ["CPI", "GDP"] and data["generated_at"].startswith("2026-11-29")


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Calendar snapshot checks passed.")
