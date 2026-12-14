import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import sectors as sc
import breadth_nightly as bn

REAL = {  # labels seen on the real index pages
    "Information Technology": "Technology", "Health Care": "Health Care", "Financials": "Financials", "Real Estate": "Real Estate",
    "Communication Services": "Communication Services", "Consumer Staples": "Consumer Staples", "Utilities": "Utilities", "Energy": "Energy",
    "Technology": "Technology", "Telecommunications": "Communication Services", "Basic Materials": "Materials", "Industrials": "Industrials",
    "Banks": "Financials", "Investment Banking and Brokerage Services": "Financials", "Closed End Investments": "Financials",
    "Real Estate Investment Trusts": "Real Estate", "Gas, Water and Multi-utilities": "Utilities", "Industrial Support Services": "Industrials",
    "Personal Care, Drug and Grocery Stores": "Consumer Staples", "Industrial Metals and Mining": "Materials", "Software and Computer Services": "Technology",
    "Life Insurance": "Financials", "Aerospace and Defense": "Industrials", "Travel and Leisure": "Consumer Discretionary", "Retailers": "Consumer Discretionary",
    "Telecommunications Service Providers": "Communication Services", "Pharmaceuticals, Biotechnology and Marijuana Producers": "Health Care",
    "Non-Renewable Energy": "Energy", "Beverages": "Consumer Staples", "Media": "Communication Services", "Non-life Insurance": "Financials",
    "Tobacco": "Consumer Staples", "General Industrials": "Industrials", "Medical Equipment and Services": "Health Care", "Precious Metals and Mining": "Materials",
    "Electronic and Electrical Equipment": "Industrials", "Industrial Engineering": "Industrials", "Food Producers": "Consumer Staples",
    "Construction and Materials": "Industrials", "Household Goods and Home Construction": "Consumer Discretionary", "Personal Goods": "Consumer Discretionary",
    "Chemicals": "Materials", "Leisure Goods": "Consumer Discretionary", "Finance and Credit Services": "Financials", "Electricity": "Utilities",
    "Consumer Services": "Consumer Discretionary", "Automotive": "Consumer Discretionary", "Financial Services": "Financials", "Aerospace & Defence": "Industrials",
    "Pharmaceuticals": "Health Care", "Healthcare": "Health Care", "E-Commerce": "Consumer Discretionary", "Apparel": "Consumer Discretionary",
    "Consumer goods": "Consumer Staples", "Distribution": "Industrials", "Logistics": "Industrials", "Telecommunication": "Communication Services",
    "Mechanical Engineering": "Industrials", "Insurance": "Financials", "Construction Materials": "Materials", "Biotech": "Health Care",
    "Energy technology": "Industrials", "Medical Equipment": "Health Care", "Consumer Discretionary": "Consumer Discretionary",
}


def test_every_real_label_maps():
    for label, want in REAL.items():
        assert sc.normalise(label) == want, (label, sc.normalise(label), want)
    assert sc.normalise("") is None and sc.normalise("Mystery") is None and sc.normalise("Banks [ 36 ]") == "Financials"


def row(*cells):
    return [{"text": c} for c in cells]


def test_sector_labels_per_table_layout():
    spx = [row("Symbol", "Security", "GICS Sector", "GICS Sub-Industry"), row("MMM", "3M", "Industrials", "Conglomerates"), row("AAPL", "Apple", "Information Technology", "Hardware")]
    assert sc.sector_labels(spx, "spx", 2) == ["Industrials", "Information Technology"]
    ndx = [row("Ticker", "Company", "ISIN", "ICB Industry [ 2 ]", "ICB Subsector [ 2 ]"), row("ADBE", "Adobe", "US1", "Technology", "Software")]
    assert sc.sector_labels(ndx, "ndx", 1) == ["Technology"]
    dow = [row("Company", "Exchange", "Symbol", "ISIN", "Sector"), row("3M", "NYSE", "MMM", "US1", "Industrials")]
    assert sc.sector_labels(dow, "dow", 1) == ["Industrials"]
    uk = [row("Company", "Ticker", "ISIN [ 35 ]", "FTSE industry classification benchmark sector [ 36 ]"), row("3i", "III", "GB1", "Investment Banking and Brokerage Services")]
    assert sc.sector_labels(uk, "uk100", 1) == ["Investment Banking and Brokerage Services"]
    dax = [row("Ticker", "Logo", "Company", "Prime Standard Sector", "Index weighting (%) 1"), row("ADS.DE", "", "Adidas", "Apparel", "2.5")]
    assert sc.sector_labels(dax, "dax", 1) == ["Apparel"]
    assert sc.sector_labels([row("x")], "spx", 3) == []


def members():
    return [
        {"symbol": "A", "sector": "Technology", "chg_1d": 2.0, "chg_5d": 4.0},
        {"symbol": "B", "sector": "Technology", "chg_1d": -1.0, "chg_5d": 1.0},
        {"symbol": "C", "sector": "Utilities", "chg_1d": -0.5, "chg_5d": -1.0},
        {"symbol": "D", "sector": "Financials", "chg_1d": 1.0, "chg_5d": None},
        {"symbol": "E", "sector": "Health Care", "chg_1d": -0.2, "chg_5d": 0.5},
        {"symbol": "F", "sector": None, "chg_1d": 9.0, "chg_5d": 9.0},
    ]


def test_summarize_weighted_equal_and_missing():
    eq = sc.summarize(members(), None)
    assert eq["weighted"] is False
    tech = next(r for r in eq["rows"] if r["sector"] == "Technology")
    assert tech["n"] == 2 and tech["day"] == 0.5 and tech["up_day"] == 1 and tech["week"] == 2.5
    assert all(r["sector"] != "Real Estate" for r in eq["rows"])  # empty sectors are left out, the unmapped stock too
    fin = next(r for r in eq["rows"] if r["sector"] == "Financials")
    assert fin["week"] is None
    wt = sc.summarize(members(), {"A": 300, "B": 100, "C": 1, "D": 1, "E": 1})
    assert wt["weighted"] is True
    assert round(next(r for r in wt["rows"] if r["sector"] == "Technology")["day"], 2) == 1.25  # (300*2 + 100*-1) / 400
    partial = sc.summarize(members(), {"A": 300})
    assert partial["weighted"] is False  # fewer than 70% have caps: fall back to equal weights


def test_steer_and_leaders():
    rows = [{"sector": s, "day": v} for s, v in [("Technology", 1.5), ("Financials", 1.0), ("Industrials", 0.8), ("Utilities", -0.4), ("Health Care", -0.2), ("Energy", 0.1)]]
    s = sc.steer(rows)
    assert s["label"] == "Risk-on" and s["text"] == "4 of 6 sectors up" and s["short"] == "4/6 up" and s["note"] == ""
    flipped = [dict(r, day=-r["day"]) for r in rows]
    assert sc.steer(flipped)["label"] == "Risk-off"
    flat = [dict(r, day=0.1) for r in rows]
    assert sc.steer(flat)["label"] == "Mixed"
    assert sc.steer(rows[:3]) is None
    top, bottom = sc.leaders(rows)
    assert [r["sector"] for r in top] == ["Technology", "Financials"] and bottom[0]["sector"] == "Utilities"


def test_risk_on_needs_growth_rising_and_breadth():
    def mk(vals):
        names = ["Technology", "Financials", "Industrials", "Utilities", "Health Care", "Consumer Staples", "Energy", "Materials", "Real Estate"]
        return [{"sector": n, "day": v} for n, v in zip(names, vals)]
    # Everything falling, growth falling less than defensives: ahead on the gap but not risk-on.
    falling = sc.steer(mk([-0.2, -0.3, -0.2, -1.5, -1.2, -1.4, -3.0, -0.5, -1.0]))
    assert falling["label"] == "Mixed" and "falling less" in falling["note"] and falling["up"] == 0
    # Growth up and ahead, but under half the sectors up: not risk-on either.
    narrow = sc.steer(mk([2.0, 1.5, 1.0, -0.5, -0.5, -0.5, -3.0, -2.0, -1.0]))
    assert narrow["label"] == "Mixed" and "fewer than half" in narrow["note"] and narrow["up"] == 3
    # Broad rally led by growth.
    assert sc.steer(mk([2.0, 1.5, 1.0, 0.2, 0.3, 0.1, 0.5, 1.0, 0.2]))["label"] == "Risk-on"
    # Defensives clearly ahead.
    assert sc.steer(mk([-1.0, -0.8, -0.6, 0.8, 0.9, 0.7, -1.0, -0.5, 0.2]))["label"] == "Risk-off"


def test_history_and_returns():
    candles = [{"date": f"2026-01-0{i}", "close": c} for i, c in enumerate([100, 102, 101], start=1)]
    ret = sc.daily_returns(candles)
    assert [d for d, _ in ret] == ["2026-01-02", "2026-01-03"] and round(ret[0][1], 2) == 2.0
    secs = ["Technology", "Financials", "Utilities", "Energy", "Materials", "Industrials"]
    returns = {f"S{i}": [("2026-01-02", float(i)), ("2026-01-03", -1.0)] for i in range(6)}
    days = sc.build_sector_days(returns, {f"S{i}": secs[i] for i in range(6)}, None)
    assert [d["date"] for d in days] == ["2026-01-02", "2026-01-03"] and days[0]["s"]["Energy"] == [3.0, 1]
    thin = sc.build_sector_days({"S0": [("2026-01-02", 1.0)]}, {"S0": "Technology"}, None)
    assert thin == []  # too few sectors on a day: left out


def test_nightly_writes_sector_days_and_keeps_old_on_failure():
    secs = ["Technology", "Financials", "Utilities", "Energy", "Materials", "Industrials"]
    syms = [f"S{i}" for i in range(6)]
    candles = [{"date": f"2025-{(k // 28) + 1:02d}-{(k % 28) + 1:02d}", "close": 100 + k, "high": 101 + k, "low": 99 + k} for k in range(120)]
    data = {}
    bn.run(data, ["x"], lambda i: syms, lambda s: candles, None, lambda i: dict(zip(syms, secs)), None)
    assert data["indices"]["x"]["sector_days"] and "Technology" in data["indices"]["x"]["sector_days"][-1]["s"]
    old = data["indices"]["x"]["sector_days"]
    bn.run(data, ["x"], lambda i: syms, lambda s: candles, None, lambda i: {}, None)  # sectors unreadable this time
    assert data["indices"]["x"]["sector_days"] == old


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("Sector checks passed.")
