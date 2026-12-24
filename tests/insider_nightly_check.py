import io, json, os, sys, urllib.error
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import insider_nightly as n

IDX = """Form Type   Company Name   CIK   Date Filed   File Name
4           ACME CORP                                                     111111      20261124    edgar/data/111111/0001111111-26-000001.txt
4           SMITH JOHN                                                    222222      20261124    edgar/data/111111/0001111111-26-000001.txt
4           BETA INC                                                      333333      20261124    edgar/data/333333/0003333333-26-000002.txt
8-K         OTHER                                                         444444      20261124    edgar/data/444444/0004444444-26-000003.txt
"""


def sub(code, ticker="ACME", price="12.50", shares="1000", name="Acme Corp", person="Smith John"):
    return f"""<SEC-DOCUMENT><XML><ownershipDocument><issuer><issuerName>{name}</issuerName>
<issuerTradingSymbol>{ticker}</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerName>{person}</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><officerTitle>CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable><nonDerivativeTransaction><transactionDate><value>2026-11-20</value></transactionDate>
<transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>{shares}</value></transactionShares>
<transactionPricePerShare><value>{price}</value></transactionPricePerShare></transactionAmounts>
</nonDerivativeTransaction></nonDerivativeTable></ownershipDocument></XML></SEC-DOCUMENT>"""


def test_index_dedupes_filings_and_keeps_only_form_4():
    e = n.parse_index(IDX)
    assert [x["accession"] for x in e] == ["0001111111-26-000001", "0003333333-26-000002"]
    assert e[0]["filed"] == "2026-11-24"


def test_only_open_market_buys_are_kept_with_price_and_value():
    e = n.parse_index(IDX)[0]
    b = n.buys_from_submission(sub("P"), e)
    assert len(b) == 1 and b[0]["ticker"] == "ACME" and b[0]["price"] == 12.5 and b[0]["value"] == 12500
    assert b[0]["role"] == "CEO" and b[0]["link"].startswith("https://www.sec.gov/Archives/")
    assert n.buys_from_submission(sub("S"), e) == [] and n.buys_from_submission(sub("A"), e) == []


Q4 = "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4"
TODAY = date(2026, 11, 26)


def listing(*days):
    return json.dumps({"directory": {"item": [{"name": f"form.{d}.idx"} for d in days]}})


def pages(*days):
    return {f"{Q4}/index.json": listing(*days), f"{Q4}/form.20261124.idx": IDX, f"{Q4}/form.20261125.idx": IDX,
            "https://www.sec.gov/Archives/edgar/data/111111/0001111111-26-000001.txt": sub("P"),
            "https://www.sec.gov/Archives/edgar/data/333333/0003333333-26-000002.txt": sub("P", "BETA", name="Beta Inc")}


def test_run_is_resumable_and_idempotent():
    p = pages("20261124", "20261125")
    data = {"buys": [], "days_done": []}
    assert n.run(data, TODAY, p.get, initial_days=2) is None
    assert {b["ticker"] for b in data["buys"]} == {"ACME", "BETA"}
    assert data["days_done"] == ["2026-11-24", "2026-11-25"]
    before = list(data["buys"])
    assert n.run(data, TODAY, p.get, initial_days=2) is None
    assert data["buys"] == before and data["coverage"]["docs_read_this_run"] == 0


def test_holiday_is_done_but_an_unpublished_day_is_tried_again():
    data = {"buys": [], "days_done": []}
    assert n.run(data, TODAY, pages("20261123", "20261125").get, initial_days=2) is None
    assert "2026-11-24" in data["days_done"]
    data = {"buys": [], "days_done": []}
    assert n.run(data, TODAY, pages("20261124").get, initial_days=2) is None
    assert data["days_done"] == ["2026-11-24"]


def test_days_wrongly_marked_done_by_version_1_are_read_again():
    data = {"buys": [], "days_done": ["2026-11-24", "2026-11-25"]}
    assert n.run(data, TODAY, pages("20261124", "20261125").get, initial_days=2) is None
    assert len(data["buys"]) == 2


def test_amended_filing_replaces_the_original():
    a = {"ticker": "X", "person": "P", "traded": "2026-11-01", "shares": 1, "price": 2.0, "amended": False, "filed": "2026-11-02"}
    b = dict(a, amended=True, filed="2026-11-05")
    assert n.dedupe([a, b]) == [b] and n.dedupe([b, a]) == [b]


def test_refused_requests_stop_the_run_and_mark_nothing_done():
    n.time.sleep = lambda s: None

    for code in (403, 429, 500):
        def refuse(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))
        real, n.urllib.request.urlopen = n.urllib.request.urlopen, refuse
        try:
            data = {"buys": [], "days_done": []}
            problem = n.run(data, TODAY, lambda u: n.get(u, {"ua": "x"}), initial_days=2)
        finally:
            n.urllib.request.urlopen = real
        assert f"HTTP {code}" in problem and data["days_done"] == []


def test_repeated_filing_failures_leave_the_day_undone():
    p = pages("20261124")
    p[f"{Q4}/form.20261124.idx"] = "\n".join(
        f"4  CO{i}  {100+i}  20261124  edgar/data/{100+i}/000{i}-26-00000{i}.txt" for i in range(6))

    def fetch(url):
        if url in p:
            return p[url]
        raise n.FetchError("HTTP 403")
    data = {"buys": [], "days_done": []}
    assert "403" in n.run(data, TODAY, fetch, initial_days=2) and data["days_done"] == []


def test_an_unreadable_index_is_an_error_not_an_empty_day():
    p = pages("20261124")
    p[f"{Q4}/form.20261124.idx"] = "<html>blocked</html>"
    data = {"buys": [], "days_done": []}
    assert n.run(data, TODAY, p.get, initial_days=2) and data["days_done"] == []


def test_contact_email_is_required_and_sent():
    assert n.user_agent(" me@example.com ").endswith("me@example.com")
    for bad in (None, "", "github.com/someone"):
        try:
            n.user_agent(bad)
        except SystemExit:
            continue
        raise AssertionError("a missing email must stop the job")


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("Insider nightly checks passed.")
