import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from research_desk_quotes import fetch_text, _equity_base

os.makedirs("recon", exist_ok=True)
PAGES = {"stats": "/statistics/", "income": "/financials/", "balance": "/financials/balance-sheet/", "cash": "/financials/cash-flow-statement/", "ratios": "/financials/ratios/", "ratios_q": "/financials/ratios/?p=quarterly"}
for sym in ("NVDA", "SHEL.L", "SAP.DE"):
    for key, path in PAGES.items():
        try:
            text = fetch_text(_equity_base(sym) + path)
            open(f"recon/{sym}_{key}.html", "w").write(text)
            print(sym, key, len(text))
        except Exception as exc:
            print(sym, key, "FAILED", str(exc)[:80])
        time.sleep(1.5)
