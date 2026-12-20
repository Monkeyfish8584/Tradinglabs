"""Breadth over time: how many of an index's constituents were above their 50-day average, made a new
high or a new low, for each past session. Pure functions, no Streamlit.

Uses today's constituent list for every past day, so it ignores members that joined or left.
"""

SMA = 50


def daily_flags(candles, period=SMA):
    """Per-session flags for one stock from candles sorted by date: [{'date','above50','new_high','new_low'}].

    A session needs ``period`` closes up to and including it (same rule as the live breadth), and a
    previous session for the high and low comparison.
    """
    out = []
    closes = [c["close"] for c in candles]
    for i in range(period - 1, len(candles)):
        window = closes[i - period + 1 : i + 1]
        avg = sum(window) / period
        c, p = candles[i], candles[i - 1]
        out.append({"date": c["date"], "above50": c["close"] > avg,
                    "new_high": c["high"] > p["high"], "new_low": c["low"] < p["low"]})
    return out


def aggregate(per_symbol, listed, min_share=0.5):
    """Daily counts across constituents: [{'date','n','above50','highs','lows'}], oldest first.

    ``per_symbol`` is a list of daily_flags results. A date measured by fewer than ``min_share`` of the
    listed constituents (holidays, thin data) is left out, never scaled up.
    """
    by = {}
    for flags in per_symbol:
        for f in flags or []:
            d = by.setdefault(f["date"], {"date": f["date"], "n": 0, "above50": 0, "highs": 0, "lows": 0})
            d["n"] += 1
            d["above50"] += int(f["above50"])
            d["highs"] += int(f["new_high"])
            d["lows"] += int(f["new_low"])
    return [by[k] for k in sorted(by) if listed and by[k]["n"] >= listed * min_share]


def percent_series(days, key):
    """[{'date','value'}] of ``key`` as a percentage of the constituents measured that day."""
    return [{"date": d["date"], "value": d[key] / d["n"] * 100.0} for d in days if d["n"]]


def trailing_average(series, window=5):
    out = []
    for i, p in enumerate(series):
        win = [q["value"] for q in series[max(0, i - window + 1) : i + 1]]
        out.append({"date": p["date"], "value": sum(win) / len(win)})
    return out


def steer(series, window=5, lookback=20, band=3.0):
    """Direction of a breadth series: average of the last ``window`` sessions versus the same
    average ``lookback`` sessions earlier. Returns {'label','now','then','change'} or None if too short.
    """
    if len(series) < lookback + window:
        return None
    now = sum(p["value"] for p in series[-window:]) / window
    then = sum(p["value"] for p in series[-window - lookback : -lookback]) / window
    change = now - then
    label = "Rising" if change > band else "Falling" if change < -band else "Steady"
    return {"label": label, "now": now, "then": then, "change": change}


def merge_same_week(candles):
    """One candle per calendar week. Yahoo's weekly series can end with an extra bar for the latest day, dated in the same
    week as the real weekly bar. Comparing those two says nothing about the week, so they are merged: first date kept,
    highest high, lowest low, last close.
    """
    from datetime import date

    out = []
    last_week = None
    for c in candles:
        try:
            iso = date.fromisoformat(str(c["date"])[:10]).isocalendar()
            week = (iso[0], iso[1])
        except (KeyError, ValueError):
            out.append(c)
            last_week = None
            continue
        if out and week == last_week:
            prev = dict(out[-1])
            prev["high"] = max(v for v in (prev.get("high"), c.get("high")) if isinstance(v, (int, float))) if any(isinstance(v, (int, float)) for v in (prev.get("high"), c.get("high"))) else prev.get("high")
            prev["low"] = min(v for v in (prev.get("low"), c.get("low")) if isinstance(v, (int, float))) if any(isinstance(v, (int, float)) for v in (prev.get("low"), c.get("low"))) else prev.get("low")
            if isinstance(c.get("close"), (int, float)):
                prev["close"] = c["close"]
            out[-1] = prev
        else:
            out.append(dict(c))
        last_week = week
    return out
