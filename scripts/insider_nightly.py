"""Nightly company-insider job: collect open-market insider BUYS (Form 4, code P) from SEC EDGAR.

Reads each completed day's EDGAR daily form index, downloads each new Form 4 / 4/A submission, keeps
open-market purchases and writes insider_buys.json. Resumable: a day is only marked done when fully
read. Polite: about 8 requests/second at most (SEC limit is 10), real contact in the User-Agent.
A refused or failed download is an error, never a holiday: a day only counts as a holiday when the
SEC's own folder listing leaves it out. Environment: SEC_CONTACT_EMAIL (required), DATA_FILE, INITIAL_DAYS (default 30), MAX_DOCS (default 8000), KEEP_DAYS (default 180).
"""
import json, os, re, sys, time
import urllib.request, urllib.error
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from macro_desk_insights import parse_form4

DAILY = "https://www.sec.gov/Archives/edgar/daily-index"
DATA_VERSION = 2  # version 1 files marked refused days as done, so their days are read again
INDEX_LINE = re.compile(r"^(4/A|4)\s+(.*?)\s+(\d{3,10})\s+(\d{8})\s+(edgar/data/\S+\.txt)\s*$")
XML_DOC = re.compile(r"<ownershipDocument>.*?</ownershipDocument>", re.S)


def parse_index(text):
    """Unique Form 4 / 4/A submissions from a daily form index, by accession."""
    out, seen = [], set()
    for line in text.splitlines():
        m = INDEX_LINE.match(line)
        if not m:
            continue
        form, _name, _cik, filed, path = m.groups()
        acc = os.path.basename(path)[:-4]
        if acc in seen:
            continue
        seen.add(acc)
        out.append({"form": form, "filed": f"{filed[:4]}-{filed[4:6]}-{filed[6:]}", "path": path, "accession": acc})
    return out


def issuer_of(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None, None
    name = ticker = None
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag == "issuerName" and not name:
            name = (node.text or "").strip()
        elif tag == "issuerTradingSymbol" and not ticker:
            ticker = (node.text or "").strip().upper()
    return name, ticker


def buys_from_submission(text, entry):
    m = XML_DOC.search(text)
    if not m:
        return []
    xml_text = m.group(0)
    name, ticker = issuer_of(xml_text)
    rows = parse_form4(xml_text, filed_at=entry["filed"], amended=entry["form"] == "4/A", accession=entry["accession"])
    out = []
    for t in rows:
        if t["type"] != "buy":
            continue
        out.append({"ticker": ticker, "company": name, "person": t["person"], "role": t["role"],
                    "traded": t["traded_at"], "filed": entry["filed"], "shares": t["shares"],
                    "price": t["price"], "value": t["value"], "amended": t["amended"],
                    "accession": entry["accession"],
                    "link": f"https://www.sec.gov/Archives/{entry['path']}"})
    return out


def dedupe(buys):
    """Same person, company, date, shares and price: keep the amended one, else the latest filed."""
    best = {}
    for b in buys:
        key = (b["ticker"], b["person"], b["traded"], b["shares"], b["price"])
        cur = best.get(key)
        if cur is None or (b["amended"], b["filed"]) > (cur["amended"], cur["filed"]):
            best[key] = b
    return list(best.values())


def business_days(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


class FetchError(Exception):
    """The SEC could not be read (refused, rate limited, server error or network)."""


def user_agent(email):
    email = (email or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        sys.exit("SEC_CONTACT_EMAIL is missing or not an email address. Add it as a GitHub Actions secret.")
    return f"Tradinglabs MacroDesk {email}"


def get(url, state):
    """Text of ``url``, None when it does not exist (404). Raises FetchError for anything else."""
    why = "unknown error"
    for attempt in range(3):
        time.sleep(0.125)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": state["ua"]})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            why = f"HTTP {e.code}"
            if e.code in (403, 429) and attempt < 2:
                time.sleep(30 * (attempt + 1))
        except Exception as e:
            why = type(e).__name__
    raise FetchError(f"{why} for {url}")


def listed_days(day, fetch):
    """ISO dates with a form index in the SEC folder for ``day``'s quarter."""
    text = fetch(f"{DAILY}/{day.year}/QTR{(day.month - 1) // 3 + 1}/index.json")
    if text is None:
        return set()  # the quarter's folder does not exist yet
    try:
        names = [i.get("name", "") for i in json.loads(text)["directory"]["item"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise FetchError("the SEC folder listing was not readable")
    found = (re.match(r"form\.(\d{4})(\d\d)(\d\d)\.", n) for n in names)
    return {"-".join(m.groups()) for m in found if m}


def run(data, today, fetch, max_docs=8000, initial_days=30, keep_days=180):
    """Process missing completed days into data. Returns None, or the reason it stopped early.

    ``fetch(url)`` returns text, None (404) or raises FetchError.
    """
    if data.get("version") != DATA_VERSION:
        data["days_done"] = []
        data["version"] = DATA_VERSION
    done = set(data.get("days_done", []))
    used, missed, problem = 0, 0, None
    days = [d for d in business_days(today - timedelta(days=initial_days), today - timedelta(days=1))
            if d.isoformat() not in done]
    try:
        listed = set()
        for first in {(d.year, (d.month - 1) // 3): d for d in days}.values():
            listed |= listed_days(first, fetch)
        for day in days:
            iso = day.isoformat()
            if iso not in listed:
                if any(other > iso for other in listed):
                    done.add(iso)  # later days are published and this one is not: a holiday
                continue  # otherwise not published yet, so try again next time
            idx = fetch(f"{DAILY}/{day.year}/QTR{(day.month - 1) // 3 + 1}/form.{day:%Y%m%d}.idx")
            entries = parse_index(idx or "")
            if not entries:
                raise FetchError(f"no Form 4 filings could be read from the {iso} index")
            if used + len(entries) > max_docs and used > 0:
                break
            new, streak, day_missed = [], 0, 0
            for e in entries:
                used += 1
                try:
                    text = fetch(f"https://www.sec.gov/Archives/{e['path']}")
                    streak = 0
                except FetchError:
                    streak += 1
                    if streak >= 5:
                        raise
                    text = None
                if text is None:
                    day_missed += 1
                    continue
                new += buys_from_submission(text, e)
            data["buys"] = dedupe(data.get("buys", []) + new)
            missed += day_missed
            done.add(iso)
    except FetchError as e:
        problem = str(e)
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    data["buys"] = sorted((b for b in data.get("buys", []) if b["filed"] >= cutoff),
                          key=lambda b: (b["filed"], b["traded"]), reverse=True)
    data["days_done"] = sorted(d for d in done if d >= cutoff)
    data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data["coverage"] = {"days_from": min(data["days_done"]) if data["days_done"] else None,
                        "days_to": max(data["days_done"]) if data["days_done"] else None,
                        "buys": len(data["buys"]), "docs_read_this_run": used,
                        "docs_missed_this_run": missed}
    return problem


def main():
    path = os.environ.get("DATA_FILE", "insider_buys.json")
    data = json.load(open(path)) if os.path.exists(path) else {"buys": [], "days_done": []}
    st = {"ua": user_agent(os.environ.get("SEC_CONTACT_EMAIL"))}
    problem = run(data, datetime.now(timezone.utc).date(), lambda url: get(url, st),
                  int(os.environ.get("MAX_DOCS", "8000")), int(os.environ.get("INITIAL_DAYS", "30")),
                  int(os.environ.get("KEEP_DAYS", "180")))
    json.dump(data, open(path, "w"), separators=(",", ":"))
    print(data["coverage"], f"STOPPED EARLY: {problem}" if problem else "ok")
    sys.exit(1 if problem else 0)


if __name__ == "__main__":
    main()
