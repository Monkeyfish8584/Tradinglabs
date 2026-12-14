"""Sector strength for an index: group constituents into eleven common sectors, then work out each sector's
move today and over the week (market-cap weighted when caps are known), a risk-on / risk-off steer, and the
daily sector history. Pure functions, no Streamlit.
"""
import re

SECTORS = ["Technology", "Communication Services", "Consumer Discretionary", "Consumer Staples", "Health Care", "Financials",
           "Industrials", "Materials", "Energy", "Utilities", "Real Estate"]
SHORT = {"Technology": "Tech", "Communication Services": "Comm", "Consumer Discretionary": "Disc", "Consumer Staples": "Staples",
         "Health Care": "Health", "Financials": "Fin", "Industrials": "Ind", "Materials": "Mat", "Energy": "Energy",
         "Utilities": "Util", "Real Estate": "RE"}
OFFENSIVE = {"Technology", "Communication Services", "Consumer Discretionary", "Financials", "Industrials", "Materials"}
DEFENSIVE = {"Consumer Staples", "Health Care", "Utilities", "Real Estate"}

# Ordered rules: the first keyword found in the lower-cased source label wins. Covers GICS (S&P 500, Dow), ICB (Nasdaq-100,
# FTSE 100) and the DAX "Prime Standard Sector" labels.
RULES = [
    ("real estate", "Real Estate"),
    ("telecommunication", "Communication Services"), ("communication services", "Communication Services"), ("media", "Communication Services"),
    ("health", "Health Care"), ("pharma", "Health Care"), ("biotech", "Health Care"), ("medical", "Health Care"),
    ("energy technology", "Industrials"), ("information technology", "Technology"), ("technology", "Technology"), ("software", "Technology"), ("e-commerce", "Consumer Discretionary"),
    ("bank", "Financials"), ("financ", "Financials"), ("insurance", "Financials"), ("investment banking", "Financials"), ("closed end", "Financials"), ("brokerage", "Financials"),
    ("utilit", "Utilities"), ("electricity", "Utilities"), ("gas, water", "Utilities"),
    ("energy", "Energy"), ("non-renewable", "Energy"), ("oil", "Energy"),
    ("mining", "Materials"), ("chemical", "Materials"), ("materials", "Materials"), ("construction materials", "Materials"), ("forestry", "Materials"),
    ("staples", "Consumer Staples"), ("beverage", "Consumer Staples"), ("tobacco", "Consumer Staples"), ("food", "Consumer Staples"),
    ("personal care, drug", "Consumer Staples"), ("consumer goods", "Consumer Staples"),
    ("discretionary", "Consumer Discretionary"), ("automotive", "Consumer Discretionary"), ("automobile", "Consumer Discretionary"), ("retail", "Consumer Discretionary"),
    ("travel", "Consumer Discretionary"), ("consumer services", "Consumer Discretionary"), ("leisure", "Consumer Discretionary"), ("apparel", "Consumer Discretionary"), ("personal goods", "Consumer Discretionary"),
    ("household goods", "Consumer Discretionary"),
    ("industrial", "Industrials"), ("aerospace", "Industrials"), ("defence", "Industrials"), ("defense", "Industrials"), ("construction", "Industrials"),
    ("engineering", "Industrials"), ("logistics", "Industrials"), ("distribution", "Industrials"), ("electronic and electrical", "Industrials"),
]


def normalise(label):
    """One of SECTORS for a source's sector label, or None when it does not fit."""
    text = re.sub(r"\s+", " ", re.sub(r"\[.*?\]", "", str(label or ""))).strip().lower()
    if not text:
        return None
    if text == "consumer goods":
        return "Consumer Staples"
    if text == "construction and materials":
        return "Industrials"  # ICB files construction with industrials; DAX "Construction Materials" stays Materials
    for key, sector in RULES:
        if key in text:
            return sector
    return None


def sector_labels(rows, index_id, count):
    """Raw sector label per constituent row (same order as the constituent list) from parsed Wikipedia table rows."""
    key = "industry" if index_id == "ndx" else "sector"
    for i, row in enumerate(rows):
        heads = [c["text"].strip().lower() for c in row]
        col = next((j for j, h in enumerate(heads) if key in h and "sub" not in h and "subsector" not in h), None)
        if col is not None and any(h in ("symbol", "ticker", "company") for h in heads):
            body = rows[i + 1 : i + 1 + count]
            return [r[col]["text"].strip() if len(r) > col else "" for r in body]
    return []


def _weights(members, caps):
    """Market-cap weights, or equal weights when fewer than 70% of members have a cap."""
    have = sum(1 for m in members if (caps or {}).get(m["symbol"]))
    use = bool(members) and have >= 0.7 * len(members)
    return {m["symbol"]: ((caps.get(m["symbol"]) or 0) if use else 1.0) for m in members}, use


def summarize(members, caps=None):
    """Per-sector move: [{'sector','n','day','week','up_day','up_week'}] from members with 'sector', 'chg_1d', 'chg_5d' (percent).

    `day` / `week` are weighted averages, None when no member has data. Sorted by the SECTORS order.
    """
    weights, weighted = _weights([m for m in members if m.get("sector")], caps)
    out = []
    for sector in SECTORS:
        group = [m for m in members if m.get("sector") == sector]
        if not group:
            continue
        row = {"sector": sector, "n": len(group)}
        for key, name in (("chg_1d", "day"), ("chg_5d", "week")):
            have = [m for m in group if isinstance(m.get(key), (int, float))]
            total = sum(weights.get(m["symbol"], 0) for m in have)
            if have and total > 0:
                row[name] = sum(weights[m["symbol"]] * m[key] for m in have) / total
            elif have:
                row[name] = sum(m[key] for m in have) / len(have)
            else:
                row[name] = None
            row["up_" + name] = sum(1 for m in have if m[key] > 0)
        out.append(row)
    return {"rows": out, "weighted": weighted}


def steer(rows, key="day"):
    """Risk-on / risk-off read from one window ('day' or 'week').

    Risk-on needs growth sectors beating defensives by more than 0.3 points, growth actually rising on average, and at least
    half the sectors up. Risk-off is defensives clearly ahead. Growth ahead only because everything is falling is Mixed.
    Returns {'label','text','short','note','gap','up','n'} or None when fewer than four sectors have data.
    """
    have = [r for r in rows if r.get(key) is not None]
    if len(have) < 4:
        return None
    off = [r[key] for r in have if r["sector"] in OFFENSIVE]
    dfn = [r[key] for r in have if r["sector"] in DEFENSIVE]
    n = len(have)
    up = sum(1 for r in have if r[key] > 0)
    out = {"label": "Mixed", "text": f"{up} of {n} sectors up", "short": f"{up}/{n} up", "note": "", "gap": None, "up": up, "n": n}
    if not off or not dfn:
        return out
    gap = sum(off) / len(off) - sum(dfn) / len(dfn)
    out["gap"] = gap
    off_avg = sum(off) / len(off)
    if gap > 0.3:
        if off_avg > 0 and up * 2 >= n:
            out["label"] = "Risk-on"
        else:
            out["note"] = "growth is ahead of defensives, but only because it is falling less" if off_avg <= 0 else "growth is ahead of defensives, but fewer than half the sectors are up"
    elif gap < -0.3:
        out["label"] = "Risk-off"
    return out


def leaders(rows, key="day", n=2):
    """(top n, bottom 1) sector rows by move, for the compact card line."""
    have = sorted((r for r in rows if r.get(key) is not None), key=lambda r: -r[key])
    return have[:n], have[-1:] if len(have) > n else []


def build_sector_days(returns_by_symbol, sector_of, caps=None, keep=270):
    """Daily sector history from per-stock daily returns.

    returns_by_symbol: {symbol: [(date, pct), ...]}. Returns [{'date', 's': {sector: [pct, n]}}], oldest first.
    Uses today's sector and cap weights for every past day, like the breadth history.
    """
    members = [{"symbol": s, "sector": sector_of.get(s)} for s in returns_by_symbol if sector_of.get(s)]
    weights, _ = _weights(members, caps)
    acc = {}
    for sym, series in returns_by_symbol.items():
        sector = sector_of.get(sym)
        if not sector:
            continue
        w = weights.get(sym) or 0
        for date, pct in series:
            cell = acc.setdefault(date, {}).setdefault(sector, [0.0, 0.0, 0])
            cell[0] += w * pct
            cell[1] += w
            cell[2] += 1
    days = []
    for date in sorted(acc):
        s = {}
        for sector, (num, den, n) in acc[date].items():
            if n and den > 0:
                s[sector] = [round(num / den, 3), n]
        if len(s) >= 6:  # a holiday or thin day is left out rather than shown from a few sectors
            days.append({"date": date, "s": s})
    return days[-keep:]


def daily_returns(candles):
    """[(date, pct change vs previous close)] from candles sorted by date."""
    out = []
    for prev, cur in zip(candles, candles[1:]):
        try:
            if prev["close"]:
                out.append((cur["date"], (cur["close"] / prev["close"] - 1) * 100))
        except (KeyError, TypeError, ZeroDivisionError):
            continue
    return out
