import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fundamentals as f


def table(rows, header=("TTM", "FY 2026", "FY 2025", "FY 2024")):
    head = "<tr><th>Fiscal Year</th>" + "".join(f"<th>{h}</th>" for h in header) + "</tr>"
    body = "".join("<tr><td>" + label + "</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>" for label, vals in rows)
    return f"<table>{head}{body}</table>"


def pages(rev=("300", "200", "100", "50"), ni=("30", "20", "10", "5"), ocf=("40", "30", "20", "10"), fcf=("35", "25", "15", "5"), de=("0.5", "0.4", "0.4", "0.3"), nde=("0.2", "0.2", "0.1", "0.1"), pe=("20", "25", "30", "30")):
    income = table([("Revenue Revenue Growth", rev), ("Revenue Growth", ("50%", "100%", "-", "-")), ("Net Income Net Income Growth", ni)])
    balance = table([("Total Debt Total Debt Growth", ("10", "9", "8", "7")), ("Net Cash (Debt) Net Cash Growth", ("-5", "-4", "-3", "-2"))])
    cash = table([("Operating Cash Flow Operating Cash Flow Growth", ocf), ("Free Cash Flow Free Cash Flow Growth", fcf)])
    ratios = table([("PE Ratio", pe), ("Debt / Equity Ratio", de), ("Net Debt / Equity Ratio", nde), ("Current Ratio", ("1.5", "1.5", "1.4", "1.4"))], header=("Current", "FY 2026", "FY 2025", "FY 2024"))
    return income, balance, cash, ratios


def status(data):
    return {c["key"]: c["status"] for c in f.assess(data)}


def test_parse_and_all_green():
    d = f.parse_fundamentals(*pages())
    assert d["revenue"] == [300.0, 200.0, 100.0, 50.0] and d["revenue_growth"][0] == 50.0 and d["columns"][0] == "TTM"
    assert status(d) == {"revenue": "ok", "profit": "ok", "cash": "ok", "debt": "warn"} or status(d)["debt"] in ("ok", "warn")
    assert status(d)["revenue"] == "ok" and status(d)["profit"] == "ok" and status(d)["cash"] == "ok"


def test_red_flags():
    d = f.parse_fundamentals(*pages(ni=("-5", "20", "10", "5"), ocf=("-4", "30", "20", "10"), de=("3.0", "2", "2", "2"), nde=("2.5", "2", "2", "2")))
    s = status(d)
    assert s["profit"] == "bad" and s["cash"] == "bad" and s["debt"] == "bad"


def test_warn_cases():
    d = f.parse_fundamentals(*pages(ni=("15", "20", "10", "5"), fcf=("-3", "25", "15", "5"), de=("1.5", "1", "1", "1"), nde=("1.0", "1", "1", "1")))
    s = status(d)
    assert s["profit"] == "warn" and s["cash"] == "warn" and s["debt"] == "warn"


def test_net_cash_is_ok_even_with_debt():
    d = f.parse_fundamentals(*pages(de=("1.9", "1", "1", "1"), nde=("-0.3", "1", "1", "1")))
    assert status(d)["debt"] == "ok"


def test_pe_view_vs_history():
    d = f.parse_fundamentals(*pages(pe=("45", "25", "30", "35")))
    v = f.pe_view(d, 30.0)
    assert round(v["average"], 1) == 30.0 and "above the average" in v["verdict"] and v["forward"] == 30.0
    d = f.parse_fundamentals(*pages(pe=("15", "25", "30", "35")))
    assert "below the average" in f.pe_view(d)["verdict"]
    d = f.parse_fundamentals(*pages(pe=("-", "25", "30", "35")))
    assert "not published" in f.pe_view(d)["verdict"]
    d = f.parse_fundamentals(*pages(pe=("-8", "25", "30", "35")))
    assert "n/m" in f.pe_view(d)["verdict"]


def test_missing_pages_raise_and_partial_pages_work():
    try:
        f.parse_fundamentals("", "", "", "")
        assert False
    except RuntimeError:
        pass
    inc, bal, cash, rat = pages()
    d = f.parse_fundamentals(inc, "", "", "")
    s = status(d)
    assert s["revenue"] == "ok" and s["cash"] == "na" and s["debt"] == "na"


def test_fetch_uses_all_four_pages_and_tolerates_one_failing():
    inc, bal, cash, rat = pages()
    seen = []

    def getter(url):
        seen.append(url)
        if "balance-sheet" in url:
            raise RuntimeError("429")
        return {"financials/": inc, "cash-flow-statement/": cash, "ratios/": rat}[next(k for k in ("cash-flow-statement/", "ratios/", "financials/") if url.endswith(k))]

    d = f.fetch_fundamentals("NVDA", getter=getter)
    assert len(seen) == 4 and d["revenue"][0] == 300.0 and d["total_debt"] is None


if __name__ == "__main__":
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            fn()
    print("Fundamentals checks passed.")
