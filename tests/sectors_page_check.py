import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research_desk_page as page
import sectors as sc

ROWS = [{"sector": s, "n": 3, "day": d, "week": w, "up_day": 2, "up_week": 1} for s, d, w in [
    ("Technology", 1.4, 3.0), ("Financials", 0.9, 1.0), ("Industrials", 0.5, 0.2), ("Utilities", -0.6, -1.0),
    ("Health Care", -0.2, 0.1), ("Energy", 0.1, -0.5)]]
BREADTH = {"sector_moves": {"rows": ROWS, "weighted": True}}


def test_card_lines():
    html = page._sector_card_html(BREADTH)
    assert html.count(">Risk-on</b>") == 2 and "4/6 up" in html and "Tech" in html and "+1.4%" in html and "Util" in html  # a read for the day and one for the week
    falling = [dict(r, day=-abs(r["day"]) - 0.1, week=-abs(r["week"]) - 0.1) for r in ROWS]
    assert ">Risk-on</b>" not in page._sector_card_html({"sector_moves": {"rows": falling}})
    assert page._sector_card_html({}) == "" and page._sector_card_html({"sector_moves": {"rows": []}}) == ""
    card = page._strip_card(page.MACRO_INDICES[0], {"available": True, "change_pct": 0.5, "breadth": dict(BREADTH, ready=True, listed=10, above50=5, new_highs=2, new_lows=1)}, False)
    assert "md-sect" in card


def test_table_and_figures():
    page._current_theme = lambda: "Light"
    table = page._sector_table_html(ROWS, "day")
    assert "Technology" in table and "+1.40%" in table and "2/3 up" in table
    assert "—" in page._sector_table_html([dict(ROWS[0], week=None)], "week")
    secs = ["Technology", "Financials", "Utilities", "Energy", "Materials", "Industrials"]
    days = [{"date": f"2026-01-{k:02d}", "s": {s: [(k % 3) - 1.0, 5] for s in secs}} for k in range(1, 29)]
    heat = page.build_sector_figure(days, "Light", "Daily moves", 21)
    lines = page.build_sector_figure(days, "Dark", "Cumulative", 21)
    assert heat is not None and len(heat.data[0].z) == 6 and len(heat.data[0].z[0]) == 21
    assert lines is not None and len(lines.data) == 6
    assert page.build_sector_figure(days[:3], "Light", "Daily moves", 21) is None


def test_section_renders_all_states():
    page._current_theme = lambda: "Light"
    page.cached_breadth = lambda i: BREADTH
    page.cached_breadth_history = lambda i: {"sector_days": []}
    page._render_sector_section("spx")
    page.cached_breadth = lambda i: {}
    page._render_sector_section("spx")
    def boom(i): raise RuntimeError("x")
    page.cached_breadth = boom
    page._render_sector_section("spx")


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("Sector page checks passed.")
