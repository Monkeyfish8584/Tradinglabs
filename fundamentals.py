"""Company financial health and valuation checks from Stock Analysis statement pages.

Pure parsing and rules, no Streamlit. Figures are in the company's reporting currency (millions on the statement pages).
Column 0 of each series is TTM (or 'Current' for ratios); the rest are fiscal years, newest first.
"""
import re

from research_desk_quotes import _cell_number, fetch_text, table_rows, _equity_base

PAGES = {"income": "/financials/", "balance": "/financials/balance-sheet/", "cash": "/financials/cash-flow-statement/", "ratios": "/financials/ratios/"}


def _find(rows, name):
    """Values (newest first, first column is TTM/Current) of the first row labelled `name`, or None. Labels carry a tooltip echo
    ('Revenue Revenue Growth'), so a label equal to the name or starting with the name twice matches."""
    echo = name + " " + name.split(" ")[0]
    for row in rows:
        label = row[0]["text"].strip()
        if label == name or label.startswith(echo):
            return [_cell_number(c) for c in row[1:]]
    return None


def _header(rows):
    for row in rows:
        if row and row[0]["text"].strip() == "Fiscal Year":
            return [c["text"].strip() for c in row[1:]]
    return []


def parse_fundamentals(income_html, balance_html, cash_html, ratios_html):
    income, balance, cash, ratios = (table_rows(h) if h else [] for h in (income_html, balance_html, cash_html, ratios_html))
    out = {
        "columns": _header(income) or _header(cash),
        "revenue": _find(income, "Revenue"),
        "revenue_growth": _find(income, "Revenue Growth"),
        "net_income": _find(income, "Net Income"),
        "operating_income": _find(income, "Operating Income"),
        "operating_cash_flow": _find(cash, "Operating Cash Flow"),
        "free_cash_flow": _find(cash, "Free Cash Flow"),
        "total_debt": _find(balance, "Total Debt"),
        "net_cash": _find(balance, "Net Cash (Debt)"),
        "debt_equity": _find(ratios, "Debt / Equity Ratio"),
        "net_debt_equity": _find(ratios, "Net Debt / Equity Ratio"),
        "current_ratio": _find(ratios, "Current Ratio"),
        "pe": _find(ratios, "PE Ratio"),
    }
    if not any(out[k] for k in ("revenue", "net_income", "operating_cash_flow", "pe")):
        raise RuntimeError("Financial statements not available for this ticker")
    return out


def fetch_fundamentals(ticker, getter=None):
    get = getter or fetch_text
    base = _equity_base(ticker)
    pages = {}
    for key, path in PAGES.items():
        try:
            pages[key] = get(base + path)
        except Exception:
            pages[key] = ""
    return parse_fundamentals(pages["income"], pages["balance"], pages["cash"], pages["ratios"])


def _at(series, i):
    return series[i] if series and i < len(series) else None


def _first(series, start=0):
    for v in (series or [])[start:]:
        if v is not None:
            return v
    return None


def assess(data):
    """Four traffic-light checks: [{'key','title','status','detail'}] with status ok / warn / bad / na."""
    checks = []

    growth = data.get("revenue_growth")
    g_now = _at(growth, 0) if _at(growth, 0) is not None else _at(growth, 1)
    years_up = sum(1 for g in (growth or [])[1:4] if g is not None and g > 0)
    if g_now is None:
        checks.append(("revenue", "Revenue growing", "na", "Revenue growth not published."))
    else:
        status = "ok" if g_now > 0 else "bad"
        checks.append(("revenue", "Revenue growing", status, f"{g_now:+.1f}% over the last 12 months; grew in {years_up} of the last 3 fiscal years."))

    ni = data.get("net_income")
    ttm, fy1, fy2 = _at(ni, 0), _at(ni, 1), _at(ni, 2)
    latest = ttm if ttm is not None else fy1
    if latest is None:
        checks.append(("profit", "Profits improving", "na", "Net income not published."))
    elif latest <= 0:
        checks.append(("profit", "Profits improving", "bad", "Net income is negative over the last 12 months."))
    else:
        rising = (fy1 is None or latest >= fy1) and (fy1 is None or fy2 is None or fy1 >= fy2)
        checks.append(("profit", "Profits improving", "ok" if rising else "warn",
                       "Net income is rising year on year." if rising else "Profitable, but net income dipped in the last year or two."))

    ocf, fcf = _first(data.get("operating_cash_flow")), _first(data.get("free_cash_flow"))
    if ocf is None:
        checks.append(("cash", "Positive cash flow", "na", "Cash flow not published."))
    elif ocf <= 0:
        checks.append(("cash", "Positive cash flow", "bad", "Operating cash flow is negative: the business is not funding itself."))
    elif fcf is not None and fcf <= 0:
        checks.append(("cash", "Positive cash flow", "warn", "Operating cash flow is positive but free cash flow (after investment) is negative."))
    else:
        checks.append(("cash", "Positive cash flow", "ok", "Operating and free cash flow are both positive."))

    de, nde, cr = _first(data.get("debt_equity")), _first(data.get("net_debt_equity")), _first(data.get("current_ratio"))
    extra = f" Current ratio {cr:.1f} (above 1 means short-term bills are covered)." if cr is not None else ""
    if de is None and nde is None:
        checks.append(("debt", "Sensible debt", "na", "Debt ratios not published."))
    elif nde is not None and nde < 0:
        checks.append(("debt", "Sensible debt", "ok", "Holds more cash than debt (net cash)." + extra))
    elif de is not None:
        status = "ok" if de <= 1 else "warn" if de <= 2 else "bad"
        checks.append(("debt", "Sensible debt", status, f"Debt is {de:.2f}x shareholder equity." + extra))
    else:
        checks.append(("debt", "Sensible debt", "na", "Debt ratios not published."))

    return [{"key": k, "title": t, "status": s, "detail": d} for k, t, s, d in checks]


def pe_view(data, forward_pe=None):
    """Trailing P/E now against the company's own fiscal-year history. Industry averages are not in the free source."""
    pe = data.get("pe") or []
    now = _at(pe, 0)
    history = [v for v in pe[1:6] if v is not None and v > 0]
    view = {"now": now, "history": history, "average": None, "verdict": None, "forward": forward_pe}
    if now is None or now <= 0:
        view["verdict"] = "n/m: earnings are negative, so a P/E is not meaningful." if now is not None else "P/E not published."
        return view
    if history:
        avg = sum(history) / len(history)
        view["average"] = avg
        gap = (now / avg - 1) * 100
        view["verdict"] = (
            f"{now:.1f}x now versus its own {len(history)}-year average of {avg:.1f}x: "
            + ("above the average, so the market expects more growth than usual." if gap > 20 else
               "below the average, so lower expectations or possible undervaluation." if gap < -20 else "roughly in line with its own history.")
        )
    return view
