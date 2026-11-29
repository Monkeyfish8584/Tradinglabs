"""Save the red-folder calendar to calendar.json. Runs on a schedule from GitHub Actions, where the Forex Factory
download works from a fresh address. A feed that fails keeps what was saved before. Environment: DATA_FILE.
"""
import json, os, sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import calendar_snapshot as cs


def run(data, fetch_feeds, now=None):
    """fetch_feeds() -> list of event lists, one per feed that was readable (may be empty). Returns the updated data."""
    now = now or datetime.now(timezone.utc)
    old = cs.deserialize(data.get("events"))
    fresh = [e for feed in fetch_feeds() for e in feed]
    data["events"] = cs.serialize(cs.merge(old, fresh, now))
    data["generated_at"] = now.isoformat(timespec="seconds")
    return data


def main():
    import time
    from research_desk_quotes import FF_CALENDAR_URLS, fetch_text, parse_ff_calendar

    def fetch_feeds():
        out = []
        for url in FF_CALENDAR_URLS:
            for attempt in range(3):
                try:
                    out.append(parse_ff_calendar(json.loads(fetch_text(url))))
                    break
                except Exception as exc:
                    print("feed failed", url, type(exc).__name__)
                    time.sleep(20 * (attempt + 1))
        return out

    path = os.environ.get("DATA_FILE", "calendar.json")
    data = json.load(open(path)) if os.path.exists(path) else {}
    run(data, fetch_feeds)
    data.pop("feeds_read", None)
    json.dump(data, open(path, "w"), separators=(",", ":"))
    print(len(data["events"]), "events saved")


if __name__ == "__main__":
    main()
