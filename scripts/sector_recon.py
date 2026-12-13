import os, sys, collections
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research_desk_page as page
from research_desk_quotes import fetch_text, table_rows

out = []
for iid, src in page.BREADTH_SOURCES.items():
    html = fetch_text(src["url"])
    rows = table_rows(html)
    syms = page.constituent_symbols(html, iid)
    # find the header row used by constituent_symbols: the one just before the first symbol row
    hdr = None
    if iid == "dax":
        for i, r in enumerate(rows):
            if r and r[0]["text"].strip() == "Ticker":
                hdr, first = r, i + 1
                break
    for i, r in ([] if hdr else enumerate(rows)):
        if any(c["text"].strip().upper() == syms[0].split(".")[0].replace("-", ".") for c in r[:4]) and i > 0:
            hdr = rows[i - 1]; first = i; break
    out.append(f"== {iid} symbols={len(syms)}")
    if hdr is None:
        out.append("no header found"); continue
    heads = [c["text"].strip() for c in hdr]
    out.append("HEADER: " + " | ".join(heads))
    for ci, h in enumerate(heads):
        if "sector" in h.lower() or "industry" in h.lower() or "icb" in h.lower():
            cnt = collections.Counter(r[ci]["text"].strip() for r in rows[first:first + len(syms)] if len(r) > ci)
            out.append(f"COL {ci} {h!r}: " + "; ".join(f"{k} x{v}" for k, v in cnt.most_common()))
    out.append("SAMPLE ROW: " + " | ".join(c["text"].strip()[:30] for c in rows[first]))
os.makedirs("recon", exist_ok=True)
open("recon/sectors.txt", "w").write("\n".join(out))
print("\n".join(out))
