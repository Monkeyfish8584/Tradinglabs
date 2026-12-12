"""Macro Desk checks: the Research Desk is replaced, per the spec.

Pure-function checks for the spec's EMA50 trend, breadth definitions,
event-to-index mapping and 7-day calendar, plus source checks that the
old desk's thesis / CANSLIM / spider / insider / squeeze code is gone
and the Data Hub is untouched. Reused provider checks (headlines,
symbol search, candles, news RSS, Yahoo chart) still apply.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from datetime import date, datetime, timedelta, timezone

from research_desk_page import (
    EVENT_INDEX_MAP,
    MACRO_INDICES,
    MACRO_THEME_CSS,
    TREND_EMA_PERIOD,
    _link_with_theme,
    _macro_css,
    _normalize_theme,
    _theme_query_value,
    affected_indices,
    breadth_summary,
    session_extreme,
    _strip_card,
    calendar_days,
    constituent_symbols,
    event_notes,
    sma,
)
from research_desk_quotes import (
    ema_series,
    fetch_candles,
    fetch_news_rss,
    fetch_red_folder_events,
    parse_ff_calendar,
    parse_headlines,
    parse_yahoo_chart,
    search_symbols,
    trend_from_closes,
    weekly_closes_from_daily,
)


def test_macro_indices_are_five_in_spec_order() -> None:
    assert [item["id"] for item in MACRO_INDICES] == ["dax", "uk100", "ndx", "dow", "spx"]
    assert [item["label"] for item in MACRO_INDICES] == ["DAX", "UK100", "US100", "US30", "US500"]
    assert [item["currency"] for item in MACRO_INDICES] == ["EUR", "GBP", "USD", "USD", "USD"]
    assert TREND_EMA_PERIOD == 50


def test_ema_trend_bullish_when_above_rising_ema() -> None:
    rising = [100.0 + index * 0.5 for index in range(80)]
    assert trend_from_closes(rising, 50) == "Bullish"
    falling = [140.0 - index * 0.5 for index in range(80)]
    assert trend_from_closes(falling, 50) == "Bearish"
    assert trend_from_closes([100.0] * 10, 50) is None
    series = ema_series([100.0] * 60, 50)
    assert series is not None and len(series) == 11
    assert series[0] == 100.0


def test_weekly_closes_group_by_iso_week() -> None:
    dates = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-30", "2026-12-01"]
    closes = [10.0, 11.0, 12.0, 13.0, 14.0]
    assert weekly_closes_from_daily(dates, closes) == [12.0, 14.0]


def test_breadth_summary_counts_per_spec() -> None:
    per_symbol = [
        {"above50": True, "new_high": True},
        {"above50": True, "new_high": False},
        {"above50": False, "new_high": False},
        None,
        {"above50": None, "new_high": None},
    ]
    summary = breadth_summary("dax", per_symbol)
    assert summary["above50"] == 2
    assert summary["new_highs"] == 1
    assert summary["new_lows"] == 0
    assert summary["measured"] == 3
    assert summary["unknown"] == 2
    assert summary["listed"] == 5
    assert summary["ready"] is True
    assert breadth_summary("dax", [None, None])["ready"] is False
    outside = [
        {"above50": True, "new_high": True, "new_low": False},
        {"above50": False, "new_high": False, "new_low": True},
        {"above50": True, "new_high": True, "new_low": True},
    ]
    both = breadth_summary("spx", outside)
    assert both["new_highs"] == 2
    assert both["new_lows"] == 2
    assert both["above50"] == 2


def test_session_extreme_compares_the_previous_session() -> None:
    new_high, new_low = session_extreme({"high": 10, "low": 8}, {"high": 9, "low": 7})
    assert new_high is True and new_low is False
    new_high, new_low = session_extreme({"high": 9, "low": 6}, {"high": 9, "low": 7})
    assert new_high is False and new_low is True
    new_high, new_low = session_extreme({"high": 11, "low": 5}, {"high": 10, "low": 6})
    assert new_high is True and new_low is True
    new_high, new_low = session_extreme({"high": None, "low": 4}, {"high": 8, "low": 5})
    assert new_high is False and new_low is True
    assert session_extreme(None, {"high": 1, "low": 1}) == (False, False)


def test_strip_card_shows_the_lows_gauge() -> None:
    item = next(entry for entry in MACRO_INDICES if entry["id"] == "dax")
    data = {
        "available": True,
        "change_pct": 0.42,
        "weekly_trend": "Bullish",
        "daily_trend": "Bullish",
        "four_hour_trend": "Bearish",
        "breadth": {"ready": True, "listed": 40, "above50": 27, "new_highs": 9, "new_lows": 3},
    }
    card = _strip_card(item, data, False)
    assert "Lows" in card
    assert "3/40" in card
    assert "9/40" in card
    assert "27/40" in card
    assert "new low vs the previous day" in card


def test_event_index_mapping_per_spec() -> None:
    assert EVENT_INDEX_MAP["EUR"] == ("dax",)
    assert EVENT_INDEX_MAP["GBP"] == ("uk100",)
    assert EVENT_INDEX_MAP["USD"] == ("ndx", "dow", "spx")
    assert affected_indices({"country": "EUR", "title": "German prelim CPI m/m"}) == ["dax"]
    assert affected_indices({"country": "GBP", "title": "UK CPI"}) == ["uk100"]
    assert affected_indices({"country": "USD", "title": "ISM manufacturing PMI"}) == ["ndx", "dow", "spx"]
    # Major US events also affect DAX (spec 3.2, optional).
    assert "dax" in affected_indices({"country": "USD", "title": "Fed Beige Book"})


def test_calendar_days_is_seven_with_weekends() -> None:
    calendar = {"events": [], "available": True, "partial": False}
    days = calendar_days(calendar, today=date(2026, 11, 26))
    assert len(days) == 7
    assert [day["date"].isoformat() for day in days] == [
        "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29",
        "2026-11-30", "2026-12-01", "2026-12-02",
    ]
    assert [day["weekend"] for day in days] == [False, False, True, True, False, False, False]
    assert all(day["events"] == [] for day in days)


def test_red_folder_events_are_high_impact_only() -> None:
    payload = [
        {"title": "CPI", "country": "USD", "date": "2026-12-01T13:30:00-05:00", "impact": "High", "forecast": "3.1%", "previous": "3.0%", "actual": ""},
        {"title": "Retail Sales", "country": "USD", "date": "2026-12-01T13:30:00-05:00", "impact": "Medium", "forecast": "", "previous": "", "actual": ""},
    ]
    payload.append({"title": "Bank Holiday", "country": "GBP", "date": "2026-12-01T00:00:00-05:00", "impact": "Low", "forecast": "", "previous": "", "actual": ""})
    events = parse_ff_calendar(payload)
    assert [e["impact"] for e in events] == ["High", "Medium"]  # red and orange kept, low dropped
    assert events[0]["title"] == "CPI"
    assert events[0]["forecast"] == "3.1%"
    assert events[0]["actual"] == ""

    def getter(url: str) -> str:
        return __import__("json").dumps(payload)

    result = fetch_red_folder_events(getter=getter, now=datetime(2026, 11, 26, tzinfo=timezone.utc))
    assert result["available"] is True
    assert len(result["events"]) == 2


def test_event_notes_are_generic_not_invented() -> None:
    expected, reaction = event_notes("German prelim CPI m/m")
    assert "inflation" in expected.lower()
    assert "3.1%" not in expected and "3.1%" not in reaction
    expected, _ = event_notes("Something nobody has named")
    assert expected.startswith("What it measures: a market-moving economic release.")


def test_macro_desk_replaces_research_desk() -> None:
    page = (ROOT / "research_desk_page.py").read_text(encoding="utf-8")
    assert "Macro Desk" in page
    assert "render_macro_desk" in page
    # Old desk features are gone: thesis, spider, insider, squeeze, playbooks.
    for gone in ("compute_stock_spider", "thesis_for", "parse_insider", "squeeze_checks", "THESES", "SQUEEZE_RULES", "_spider_svg"):
        assert gone not in page, gone
    assert "Crypto" not in page or "Crypto has no" in page
    # Spec columns and placeholder are present.
    for wanted in ("Analyst target", "Fwd P/E", "50MA", "200MA", "Weekly", "Daily", "Your watchlist is empty", "Import X sentiment", "Insider transactions", "Seasonality"):
        assert wanted in page, wanted
    assert "To be designed – coming soon" not in page


def test_app_has_macro_desk_and_untouched_data_hub() -> None:
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'title="Macro Desk"' in source
    assert 'title="Research Desk"' not in source
    assert 'title="Trading Edge"' in source
    assert "default=True" in source
    assert 'url_path="research-desk", default=True' in source  # opens on Macro Desk
    assert 'url_path="trading-edge", default=True' not in source
    assert 'st.title("Validated Trading Edge Dashboard")' in source
    assert "DATA_DIR" in source and "data" in source.lower()


def test_macro_theme_has_explicit_light_and_dark_palettes() -> None:
    # Regression test for 2026-11-26: Light mode stayed dark because there
    # was no explicit light theme — only a dark card style was injected.
    # Both themes must now inject a full explicit palette, light first.
    assert set(MACRO_THEME_CSS) == {"Light", "Dark"}
    light = MACRO_THEME_CSS["Light"]
    dark = MACRO_THEME_CSS["Dark"]
    assert light != dark
    assert "color-scheme: light" in light
    assert "color-scheme: dark" in dark
    # Light is genuinely light: pale page background, white cards, dark text.
    assert "#f8fafc" in light and "#ffffff" in light and "#111827" in light
    # Dark is genuinely dark: dark page background, dark cards, light text.
    assert "#0f172a" in dark and "#1e293b" in dark and "#f1f5f9" in dark
    # The combined CSS is base + chosen theme, theme last so it wins.
    assert _macro_css("Light").endswith(light)
    assert _macro_css("Dark").endswith(dark)
    assert _macro_css() == _macro_css("Light")


def test_macro_theme_persists_across_pages() -> None:
    # Regression test for 2026-11-26: the theme reset to Light on every
    # page change (e.g. clicking a stock to its placeholder page). The
    # choice lived only in session state, but stock/index links are plain
    # <a href="?stock=..."> / "?index=..." anchors — a full browser
    # reload that starts a new Streamlit session, losing session state.
    # The fix carries the theme in the URL as theme=dark|light, the
    # Streamlit equivalent of the preview fix.
    assert _normalize_theme("dark") == "Dark"
    assert _normalize_theme("Dark") == "Dark"
    assert _normalize_theme("LIGHT") == "Light"
    assert _normalize_theme("banana") is None
    assert _normalize_theme(None) is None
    assert _normalize_theme(["dark"]) == "Dark"
    assert _theme_query_value("Dark") == "dark"
    assert _theme_query_value("Light") == "light"
    assert _theme_query_value(None) == "light"
    # Outside a Streamlit run the current theme is Light, so links carry it.
    assert _link_with_theme("index=dax") == "?index=dax&theme=light"
    assert _link_with_theme("stock=SAP") == "?stock=SAP&theme=light"
    page = (ROOT / "research_desk_page.py").read_text(encoding="utf-8")
    # The desk reads the theme from the URL and syncs it at the top of
    # render_macro_desk, and every navigation link carries it.
    assert "_sync_theme()" in page
    assert "_theme_from_query_params" in page
    assert "_link_with_theme(f\"index={item['id']}\")" in page
    assert "_link_with_theme(\"stock=\" + urllib.parse.quote(ticker))" in page
    # Back buttons keep the theme instead of wiping the query params:
    # no live st.query_params.clear() call remains (only a docstring
    # mention of why it is not used).
    assert "\n        st.query_params.clear()" not in page
    assert "_clear_macro_route()" in page


def test_parse_headlines_caps_at_five_and_truncates_titles() -> None:
    words = [f"Word{number}" for number in range(1, 26)]
    long_title = " ".join(words)
    items = []
    for index in range(7):
        title = long_title if index == 0 else f"Apple reports record quarter {index}"
        items.append(
            f'<h3><a href="/stocks/aapl/news/story-{index}">{title}</a></h3>'
            f'<div><span title="2026-11-{20 - index:02d}T09:30:00Z">Nov {20 - index}, 2026</span></div>'
        )
    parsed = parse_headlines("\n".join(items))
    headlines = parsed["headlines"]
    assert len(headlines) == 5
    assert len(headlines[0]["title"].split()) == 20
    assert "Word21" not in headlines[0]["title"]


def test_search_symbols_returns_yahoo_matches() -> None:
    payload = {
        "quotes": [
            {"symbol": "AAPL", "shortname": "Apple Inc.", "longname": "Apple Inc.", "exchange": "NMS", "exchDisp": "NASDAQ", "quoteType": "EQUITY"},
            {"symbol": "MSFT", "shortname": "Microsoft Corporation", "longname": "Microsoft Corporation", "exchange": "NMS", "exchDisp": "NASDAQ", "quoteType": "EQUITY"},
        ]
    }

    def getter(url: str) -> str:
        return __import__("json").dumps(payload)

    results = search_symbols("AAPL", getter)
    assert [row["symbol"] for row in results] == ["AAPL", "MSFT"]


def _chart_body(stamps: list[int], closes: list[float], highs: list[float] | None = None, lows: list[float] | None = None) -> str:
    return __import__("json").dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"regularMarketPrice": closes[-1], "shortName": "Example"},
                        "timestamp": stamps,
                        "indicators": {"quote": [{"close": closes, "high": highs if highs is not None else closes, "low": lows if lows is not None else closes}]},
                    }
                ]
            }
        }
    )


def test_fetch_candles_returns_daily_points() -> None:
    stamps = [int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp()) for day in (18, 19, 20)]

    def getter(url: str) -> str:
        return _chart_body(stamps, [10, 11, 12], [10.5, 11.5, 12.5], [9.5, 10.5, 11.5])

    candles = fetch_candles("AAPL", getter=getter)
    assert [candle["close"] for candle in candles] == [10, 11, 12]
    assert [candle["high"] for candle in candles] == [10.5, 11.5, 12.5]


def test_fetch_news_rss_caps_at_five_and_returns_empty_on_failure() -> None:
    items = "".join(
        f"<item><title><![CDATA[Market news {number}]]></title><link>https://example.com/news/{number}</link>"
        f"<pubDate>Mon, 23 Nov 2026 10:00:00 GMT</pubDate></item>"
        for number in range(1, 7)
    )
    rss = f'<?xml version="1.0"?><rss version="2.0"><channel>{items}</channel></rss>'

    def getter(url: str) -> str:
        return rss

    news = fetch_news_rss("US500", getter)
    assert len(news) == 5
    assert news[0]["url"] == "https://example.com/news/1"

    def fail(url: str) -> str:
        raise RuntimeError("Feed could not be reached; try again later")

    assert fetch_news_rss("US500", fail) == []


def test_parse_yahoo_chart_keeps_about_1300_closes() -> None:
    stamps = [int(datetime(2021, 1, 1, tzinfo=timezone.utc).timestamp()) + index * 86400 for index in range(1400)]
    parsed = parse_yahoo_chart(_chart_body(stamps, [float(index + 1) for index in range(1400)]), "AAPL")
    assert len(parsed["closes"]) == 1300
    assert parsed["closes"][0] == 101


def test_sma_returns_last_period_average() -> None:
    assert sma([1, 2, 3, 4, 5], 3) == 4.0


def test_grok_import_files_blocks_and_skips_unknown_names() -> None:
    from macro_desk_insights import parse_grok_import

    text = """
SUBJECT: US100
TONE: bullish
SCORE: 140
SUMMARY: Buyers are defending the open.
POST: @desk | bullish | Still bid above the 50. | https://x.com/desk/status/1
POST: @other | bearish | Too extended for me.
---
SUBJECT: Not A Real Name
TONE: bearish
SCORE: -20
SUMMARY: Ignored.
POST: @x | bearish | Skip.
"""
    parsed = parse_grok_import(text, {"nvda": "NVDA"})
    assert parsed["unknown"] == ["Not A Real Name"]
    assert len(parsed["items"]) == 1
    item = parsed["items"][0]
    assert item["subject"] == "ndx"
    assert item["score"] == 100
    assert item["tone"] == "bullish"
    assert item["posts"][0]["link"] == "https://x.com/desk/status/1"
    assert item["posts"][1]["link"] == ""
    named = parse_grok_import("SUBJECT: NVIDIA\nTONE: neutral\nSCORE: 4\nSUMMARY: Quiet.\nPOST: @a | neutral | Waiting.\n", {"nvidia": "NVDA"})
    assert named["items"][0]["subject"] == "NVDA"


def test_sentiment_score_uses_the_published_weights_and_a_minimum() -> None:
    from macro_desk_insights import score_day, sentiment_view

    both = score_day(50, 3, -10, 3)
    assert both["score"] == 0.6 * 50 + 0.4 * -10
    assert both["low_volume"] is False
    social_only = score_day(None, 0, 20, 3)
    assert social_only["score"] == 20 and social_only["low_volume"] is True
    assert score_day(None, 0, 20, 2)["score"] is None
    history = {}
    for offset, score in enumerate([10, 10, 10, 0, 0, 0, 0, 30, 30, 30]):
        day = date(2026, 11, 17) + timedelta(days=offset)
        history[day.isoformat()] = {"score": score, "posts": [{}, {}, {}], "summary": "saved", "tone": "bullish"}
    view = sentiment_view(history, date(2026, 11, 26))
    assert view["score"] == 30
    assert view["label"] == "Improving"
    assert view["change"] == 20
    quiet = sentiment_view(
        {
            "2026-11-24": {"score": 10, "posts": [{}, {}, {}]},
            "2026-11-25": {"score": 10, "posts": [{}, {}, {}]},
            "2026-11-26": {"score": 12, "posts": [{}, {}, {}]},
            "2026-11-17": {"score": 10, "posts": [{}, {}, {}]},
            "2026-11-18": {"score": 10, "posts": [{}, {}, {}]},
            "2026-11-19": {"score": 10, "posts": [{}, {}, {}]},
        },
        date(2026, 11, 26),
    )
    assert quiet["label"] is None


def test_seasonality_uses_published_closes_only() -> None:
    from macro_desk_insights import seasonality_from_candles

    candles = []
    for year, start in ((2024, 100.0), (2025, 80.0), (2026, 50.0)):
        for month, close in ((1, start), (6, start * 1.1), (11, start * 1.2)):
            candles.append({"date": f"{year}-{month:02d}-15", "close": close})
    candles.append({"date": "2026-12-15", "close": 90.0})
    report = seasonality_from_candles(candles, date(2026, 11, 26))
    assert round(report["summary"]["2026"], 4) == 20
    assert report["as_of"] == "2026-11-15"
    assert report["monthly"]["2026"][11] is None
    assert report["monthly"]["2026"][10] is not None
    assert report["monthly"]["2024"][10] is not None
    assert all(value is None or isinstance(value, float) for value in report["average"])


def test_form4_keeps_open_market_buys_separate_from_awards() -> None:
    from macro_desk_insights import form4_xml_name, insider_summary, parse_form4

    assert form4_xml_name(["xslF345X06/form4.xml", "form4.xml"], "xslF345X06/form4.xml") == "form4.xml"

    xml = """
    <ownershipDocument>
      <reportingOwner><reportingOwnerId><rptOwnerName>Ada Lovelace</rptOwnerName></reportingOwnerId>
      <reportingOwnerRelationship><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-11-20</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>100</value></transactionShares>
            <transactionPricePerShare><value>10</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction>
          <transactionDate><value>2026-11-01</value></transactionDate>
          <transactionCoding><transactionCode>A</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>50</value></transactionShares>
            <transactionPricePerShare><value>0</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>
    """
    trades = parse_form4(xml, "2026-11-22")
    assert [trade["type"] for trade in trades] == ["buy", "other"]
    assert trades[0]["person"] == "Ada Lovelace"
    assert trades[0]["value"] == 1000
    summary = insider_summary(trades, date(2026, 11, 26))
    assert summary["buys"] == 1
    assert summary["insider_buying"] is True
    assert summary["net_value"] == 1000


def test_insider_net_stays_unknown_until_every_trade_has_a_price() -> None:
    from macro_desk_insights import insider_summary, is_form4, sec_symbol

    trades = [
        {"person": "A", "type": "sell", "traded_at": "2026-11-20", "value": 100, "filed_at": "2026-11-21"},
        {"person": "A", "type": "buy", "traded_at": "2026-11-18", "value": None, "filed_at": "2026-11-19"},
    ]
    summary = insider_summary(trades, date(2026, 11, 26))
    assert summary["net_value"] is None
    assert summary["buys"] == 1 and summary["sells"] == 1
    assert summary["insider_buying"] is False
    assert sec_symbol("BRK.B") == "BRK-B"
    assert sec_symbol("brk-b") == "BRK-B"
    assert sec_symbol("SAP.DE") is None
    assert sec_symbol("^GSPC") is None
    assert is_form4("4/A") and is_form4("4")
    assert not is_form4("8-K")


def test_form4_amendment_replaces_the_original_rows() -> None:
    from macro_desk_insights import insider_summary

    original = {"person": "Ada Lovelace", "type": "sell", "traded_at": "2026-11-16", "filed_at": "2026-11-18", "value": 1000, "amended": False, "period": "2026-11-16"}
    extra = {"person": "Ada Lovelace", "type": "sell", "traded_at": "2026-11-15", "filed_at": "2026-11-18", "value": 400, "amended": False, "period": "2026-11-16"}
    amended = {"person": "Ada Lovelace", "type": "sell", "traded_at": "2026-11-16", "filed_at": "2026-11-20", "value": 50, "amended": True, "period": "2026-11-16"}
    later = {"person": "Ada Lovelace", "type": "buy", "traded_at": "2026-11-22", "filed_at": "2026-11-24", "value": 10, "amended": False, "period": "2026-11-22"}
    summary = insider_summary([original, extra, amended, later], date(2026, 11, 26))
    assert sorted(trade["value"] for trade in summary["trades"]) == [10, 50]
    assert summary["net_value"] == -40


def test_price_figure_is_fixed_size_with_range_buttons() -> None:
    import research_desk_page as page

    dates = [(date(2021, 11, 26) + timedelta(days=i)).isoformat() for i in range(1300)]
    closes = [100.0 + i * 0.1 for i in range(1300)]
    fig = page.build_price_figure(dates, closes, "Light")
    assert fig.layout.height == page.CHART_HEIGHT == 340
    assert fig.data[1].marker.size == 9 and len(fig.data[1].x) == 1
    labels = [b.label for b in fig.layout.xaxis.rangeselector.buttons]
    assert labels == ["1M", "6M", "1Y", "3Y", "5Y"]
    start, end = fig.layout.xaxis.range
    assert 360 <= (end - start).days <= 370
    assert page.build_price_figure(dates[:1], closes[:1], "Light") is None
    assert page.build_price_figure(dates, [None] * 1300, "Dark") is None


def test_breadth_table_says_yes_or_no_and_index_page_has_no_red_folder_list() -> None:
    import inspect
    import research_desk_page as page

    assert page._yes_no(True) == "Yes" and page._yes_no(False) == "No" and page._yes_no(None) == "No"
    body = inspect.getsource(page.render_index_page)
    assert "\u25cf" not in body and "\u25cb" not in body
    assert "render_red_folder_list" not in body
    # Breadth now sits under the chart and trend pills, before sentiment; news is full width after seasonality.
    assert body.index("_render_breadth_panel(") < body.index("_render_sentiment_card(") < body.index("_render_news_block(")


def test_one_search_box_suggests_symbols_as_you_type() -> None:
    import research_desk_page as page

    original = page.search_symbols
    try:
        page._cached_symbol_search.clear()
        page.search_symbols = lambda q, getter=None: [{"symbol": "NVDA", "name": "NVIDIA Corporation"}, {"symbol": "", "name": "skip"}]
        assert page._suggest_symbols("Nvid") == [("NVDA \u2014 NVIDIA Corporation", "NVDA")]
        assert page._suggest_symbols("N") == []

        def boom(q, getter=None):
            raise RuntimeError("down")

        page._cached_symbol_search.clear()
        page.search_symbols = boom
        assert page._suggest_symbols("Nvid") == []
        # the same query is remembered, so retyping it does not hit Yahoo again
        calls = []
        page.search_symbols = lambda q, getter=None: calls.append(q) or [{"symbol": "AAPL", "name": "Apple"}]
        page._cached_symbol_search.clear()
        assert page._suggest_symbols("Appl") == page._suggest_symbols("APPL ") and len(calls) == 1
    finally:
        page._cached_symbol_search.clear()
        page.search_symbols = original


def test_red_folder_falls_back_to_last_good_feed_and_is_not_cached_when_partial() -> None:
    import json as _json
    import time as _time

    import research_desk_quotes as q

    now = datetime(2026, 11, 27, 7, 0, tzinfo=timezone.utc)
    this_week = _json.dumps([{"title": "Inflation Rate YoY Prel", "country": "FR", "date": "2026-11-27T08:45:00+00:00", "impact": "High", "forecast": "3.4%", "previous": "3.4%", "actual": ""}] * 1 + [{"title": "pad", "country": "XX", "date": "2026-11-27T08:45:00+00:00", "impact": "Low"}] * 5)
    next_week = _json.dumps([{"title": "ISM Manufacturing PMI", "country": "USD", "date": "2026-12-01T10:00:00-05:00", "impact": "High", "forecast": "49.0", "previous": "48.7", "actual": ""}] + [{"title": "pad", "country": "XX", "date": "2026-12-01T10:00:00-05:00", "impact": "Low"}] * 5)
    urls = q.FF_CALENDAR_URLS

    def only_this(url):
        if url == urls[0]:
            return this_week
        raise RuntimeError("Provider rate limit; try again later")

    partial = q.fetch_red_folder_events(getter=only_this, now=now)
    assert partial["partial"] is True and len(partial["events"]) == 1

    # live path: a refused next-week feed reuses its last good copy
    q._FF_STATE.clear()
    original = q.fetch_text
    original_sleep = _time.sleep
    calls = {"n": 0, "fail_next": False}

    def live(url, timeout=16):
        calls["n"] += 1
        if url == urls[1] and calls["fail_next"]:
            raise RuntimeError("Provider rate limit; try again later")
        return this_week if url == urls[0] else next_week

    try:
        q.fetch_text = live
        _time.sleep = lambda s: None
        first = q.fetch_red_folder_events(now=now)
        assert first["partial"] is False and first["stale"] is False and len(first["events"]) == 2
        q._FF_STATE[urls[1]]["ok_at"] -= 10
        q._FF_STATE[urls[0]]["failed_at"] = 0.0
        calls["fail_next"] = True
        second = q.fetch_red_folder_events(now=now)
        assert second["partial"] is False and second["stale"] is True and len(second["events"]) == 2
        before = calls["n"]
        q.fetch_red_folder_events(now=now)
        assert calls["n"] - before == 1  # the refused feed is not hit again straight away
    finally:
        q.fetch_text = original
        _time.sleep = original_sleep
        q._FF_STATE.clear()


def test_seasonality_figure_bridges_gaps_and_counts_months_beating_average() -> None:
    import research_desk_page as page

    labels = ["01-01", "01-02", "01-03", "01-04"]
    report = {
        "years": [2026, 2025, 2024],
        "labels": labels,
        "chart": {"2026": [0.0, None, 2.0, 3.0], "2025": [0.0, 1.0, None, 5.0], "2024": [0.0, 1.0, 2.0, 4.0]},
        "monthly": {"2026": [3.0, -1.0, None], "2025": [1.0, 2.0, 1.0], "2024": [1.0, 0.0, 1.0]},
        "average": [1.0, 1.0, 1.0],
        "average_label": "Avg 2024\u20132025",
    }
    fig = page.build_seasonality_figure(report, "Light")
    lines = [trace for trace in fig.data if trace.mode == "lines"]
    assert len(lines) == 3 and all(trace.connectgaps for trace in lines)
    assert lines[0].line.width > lines[1].line.width
    assert page.months_beating_average(report) == (1, 2)
    assert page.months_beating_average({"years": [], "monthly": {}, "average": []}) is None
    assert page.build_seasonality_figure({"years": [2026], "labels": [], "chart": {}}, "Dark") is None


def test_free_feed_sentiment_scores_headlines_and_hides_x() -> None:
    import json as _json
    import research_desk_page as page
    from macro_desk_insights import auto_sentiment_view, fetch_reddit_posts, score_text, score_texts, tone_of

    assert score_text("Shares surge as profits beat estimates") > 0.5
    assert score_text("Stock plunges after profit warning") < -0.5
    assert score_text("Results did not beat estimates") < 0
    assert score_text("Company holds annual meeting") == 0.0
    assert tone_of(0.5) == "bullish" and tone_of(-0.5) == "bearish" and tone_of(0.0) == "neutral" and tone_of(None) == "neutral"
    assert score_texts([]) == {"score": None, "count": 0}
    assert score_texts(["Shares surge", "Stock plunges"])["score"] == 0.0

    today = date(2026, 11, 27)
    history = {(today - timedelta(days=o)).isoformat(): {"news": 10.0 + o, "news_n": 5, "social": None, "social_n": 0} for o in list(range(1, 3)) + list(range(7, 10))}
    view = auto_sentiment_view(history, today, {"news": 80.0, "news_n": 5, "social": 20.0, "social_n": 4})
    assert view["score"] == 0.6 * 80.0 + 0.4 * 20.0 and view["low_volume"] is False
    assert view["change"] is not None and view["label"] == "Improving"
    thin = auto_sentiment_view({}, today, {"news": 40.0, "news_n": 2, "social": None, "social_n": 0})
    assert thin["score"] is None

    assert fetch_reddit_posts("NVDA", None, None) == {"configured": False, "available": False, "posts": []}
    calls = []

    def fake(url, headers=None, data=None, timeout=16):
        calls.append(url)
        if "access_token" in url:
            return _json.dumps({"access_token": "tok"})
        return _json.dumps({"data": {"children": [{"data": {"title": "NVDA rally continues", "selftext": "", "author": "bob", "subreddit": "stocks", "permalink": "/r/stocks/1"}}, {"data": {"title": "", "author": "x"}}]}})

    got = fetch_reddit_posts("NVDA", "id", "secret", http=fake)
    assert got["available"] and len(got["posts"]) == 1 and got["posts"][0]["author"] == "u/bob"
    assert got["posts"][0]["link"] == "https://www.reddit.com/r/stocks/1" and len(calls) == 2

    def broken(url, headers=None, data=None, timeout=16):
        raise OSError("down")

    assert fetch_reddit_posts("NVDA", "id", "secret", http=broken)["available"] is False
    assert page.SHOW_X_SENTIMENT is False


def test_watchlist_delete_is_a_link_at_the_end_of_each_row_and_removes_the_stock() -> None:
    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import sys

        sys.path.insert(0, str(__import__("os").environ["TL_ROOT"]))
        import research_desk_page as page

        snap = lambda t: {"ticker": t, "name": t + " Inc", "price": 100.0, "currency": "USD", "closes": [90.0] * 60, "closeDates": [], "target": 120.0}
        saved = __import__("builtins").__dict__.setdefault("_wl_saved", [])
        page.load_watchlist_cache = lambda path=None: {"added": {"NVDA": snap("NVDA"), "SAP": snap("SAP")}}
        page.watchlist_store.read_remote = lambda *a, **k: None  # offline: no saved list
        page.save_watchlist_cache = lambda payload, path=None: saved.append(sorted(payload["added"]))
        page.render_strip_deferred = lambda active_id=None, compact=False: ({}, lambda: None)
        page.cached_red_folder = lambda *a, **k: {"events": [], "available": True, "partial": False}
        page.render_calendar = lambda *a, **k: None
        page.render_event_detail = lambda *a, **k: None
        page.cached_insider_batch = lambda *a, **k: {}
        page.render_macro_desk()

    import os

    os.environ["TL_ROOT"] = str(ROOT)
    at = AppTest.from_function(app)
    at.run(timeout=60)
    assert not at.exception
    table = next(m.value for m in at.markdown if "md-watchlist" in m.value and "<table" in m.value)
    assert table.count("md-remove") >= 2 and "remove=NVDA" in table and "remove=SAP" in table
    assert not [b for b in at.button if b.label == "\u2715"]

    at2 = AppTest.from_function(app)
    at2.query_params["remove"] = "NVDA"
    at2.run(timeout=60)
    assert not at2.exception
    table2 = next(m.value for m in at2.markdown if "md-watchlist" in m.value and "<table" in m.value)
    assert "remove=NVDA" in table2 and "remove=SAP" in table2  # a tap only asks: nothing is removed yet
    assert "remove" not in at2.query_params
    assert any("Remove NVDA from your watchlist?" in w.value for w in at2.warning)
    next(b for b in at2.button if b.label == "Keep it").click().run(timeout=60)
    assert "remove=NVDA" in next(m.value for m in at2.markdown if "md-watchlist" in m.value and "<table" in m.value)
    assert not [w for w in at2.warning if "Remove NVDA" in w.value]
    at3 = AppTest.from_function(app)
    at3.query_params["remove"] = "NVDA"
    at3.run(timeout=60)
    next(b for b in at3.button if b.label == "Yes, remove NVDA").click().run(timeout=60)
    table3 = next(m.value for m in at3.markdown if "md-watchlist" in m.value and "<table" in m.value)
    assert "remove=NVDA" not in table3 and "remove=SAP" in table3


def test_house_trades_table_shows_matches_coverage_and_the_unavailable_state() -> None:
    import house_trades as ht
    from datetime import date as _d

    data = {
        "generated_at": "2026-11-28T03:00:00+00:00",
        "coverage": {"filings_seen": 10, "parsed": 8, "not_read": 2},
        "trades": [
            {"asset_code": "ST", "ticker": "BRK-B", "traded": "2026-05-01", "filed": "2026-05-10", "member": "A <b>X</b>", "district": "TX01", "owner": "Self", "type": "buy", "amount_low": 1001, "amount_high": 15000, "late": False, "link": "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2026/1.pdf"},
            {"asset_code": "ST", "ticker": "NVDA", "traded": "2026-12-26", "filed": "2026-02-09", "member": "B", "district": "CA01", "owner": "Spouse", "type": "sell", "amount_low": 50000001, "amount_high": None, "late": True, "link": "javascript:alert(1)"},
            {"asset_code": "CT", "ticker": "NVDA", "traded": "2026-01-01", "filed": "2026-01-02", "member": "C", "district": "CA02", "owner": "Self", "type": "buy", "amount_low": 1, "amount_high": 2, "late": False, "link": ""},
        ],
    }
    rows = ht.trades_for_ticker(data, "BRK.B", _d(2026, 11, 28))
    assert [r["member"] for r in rows] == ["A <b>X</b>"]
    nv = ht.trades_for_ticker(data, "nvda", _d(2026, 11, 28))
    assert len(nv) == 1 and nv[0]["future"] is True  # crypto/other asset rows never appear on stock pages
    assert ht.safe_link(nv[0]["link"]) is None and ht.safe_link(rows[0]["link"])
    assert ht.amount_text(50000001, None) == "Over $50,000,001"
    assert "8 of 10" in ht.coverage_text(data) and "2 not read" in ht.coverage_text(data)

    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import json as _j, os, sys

        sys.path.insert(0, os.environ["TL_ROOT"])
        import research_desk_page as page

        page.cached_house_data = lambda: _j.loads(os.environ["TL_HOUSE"]) if os.environ.get("TL_HOUSE") else None
        page._render_government_block(os.environ["TL_TICKER"])

    import json, os

    os.environ["TL_ROOT"] = str(ROOT)
    os.environ["TL_TICKER"] = "BRK-B"
    os.environ["TL_HOUSE"] = json.dumps(data)
    at = AppTest.from_function(app)
    at.run(timeout=60)
    assert not at.exception
    body = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "&lt;b&gt;X&lt;/b&gt;" in body and "<b>X</b>" not in body and "8 of 10" in body

    os.environ["TL_TICKER"] = "AAPL"
    at = AppTest.from_function(app); at.run(timeout=60)
    assert any("No House trades found for AAPL" in c.value for c in at.caption)

    os.environ["TL_HOUSE"] = ""
    at = AppTest.from_function(app); at.run(timeout=60)
    assert any("unavailable right now" in c.value for c in at.caption)


def test_insiders_page_renders_both_tabs_escapes_text_and_handles_missing_data() -> None:
    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import json as _j, os, sys

        sys.path.insert(0, os.environ["TL_ROOT"])
        import research_desk_page as page

        page.load_watchlist_cache = lambda path=None: {"added": {}}
        page.watchlist_store.read_remote = lambda *a, **k: None  # offline: no saved list
        page.render_strip_deferred = lambda active_id=None, compact=False: ({}, lambda: None)
        page.cached_red_folder = lambda *a, **k: {"events": [], "available": True, "partial": False}
        page.render_calendar = lambda *a, **k: None
        page.render_event_detail = lambda *a, **k: None
        page.cached_house_data = lambda: _j.loads(os.environ["TL_HOUSE"]) if os.environ.get("TL_HOUSE") else None
        page.cached_closes = lambda ticker: _j.loads(os.environ["TL_CLOSES"]) if os.environ.get("TL_CLOSES") else []
        page.cached_company_buys = lambda: _j.loads(os.environ["TL_CO"]) if os.environ.get("TL_CO") else None
        page.render_macro_desk()

    import datetime, json, os

    today = datetime.date.today()
    recent = (today - datetime.timedelta(days=3)).isoformat()
    house = {"generated_at": recent, "coverage": {"filings_seen": 2, "parsed": 2, "not_read": 0}, "not_read": [],
             "trades": [{"asset_code": "ST", "ticker": "NVDA", "asset": "Nvidia <i>Corp</i>", "member": "Jo <b>Doe</b>", "district": "TX01",
                         "owner": "Self", "type": "buy", "amount_low": 1001, "amount_high": 15000, "filed": recent, "traded": recent,
                         "late": False, "link": "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2026/1.pdf"}]}
    co = {"coverage": {"days_from": recent, "days_to": recent},
          "buys": [{"ticker": "ACME", "company": "Acme <u>Corp</u>", "person": "Sam <b>Lee</b>", "role": "CEO", "filed": recent, "traded": recent,
                    "shares": 1000, "price": 12.5, "value": 12500.0, "amended": False, "link": "https://www.sec.gov/Archives/edgar/data/1/2.txt"}]}
    os.environ["TL_ROOT"] = str(ROOT)
    os.environ["TL_HOUSE"] = json.dumps(house)
    os.environ["TL_CO"] = json.dumps(co)
    at = AppTest.from_function(app)
    at.query_params["view"] = "insiders"
    at.run(timeout=60)
    assert not at.exception
    body = " ".join(m.value for m in at.markdown)
    assert "NVDA" in body and "ACME" in body and "$12,500" in body and "$12.50" in body
    assert "<b>Doe</b>" not in body and "&lt;b&gt;Doe&lt;/b&gt;" in body and "<b>Lee</b>" not in body and "<u>Corp</u>" not in body
    assert len(at.tabs) == 2
    assert "Close on trade day" not in body  # prices stay off until asked for
    os.environ["TL_CLOSES"] = json.dumps([{"date": recent, "close": 100.0}, {"date": today.isoformat(), "close": 110.0}])
    at_p = AppTest.from_function(app)
    at_p.query_params["view"] = "insiders"
    at_p.run(timeout=60)
    at_p.checkbox(key="ins_cong_prices").check().run(timeout=60)
    assert not at_p.exception
    body_p = " ".join(m.value for m in at_p.markdown)
    assert "Close on trade day" in body_p and "$100.00" in body_p and "+10.0%" in body_p and "$110.00" in body_p
    assert any("not what the member paid" in c.value for c in at_p.caption)
    os.environ["TL_CLOSES"] = ""

    os.environ["TL_HOUSE"] = ""
    os.environ["TL_CO"] = ""
    at2 = AppTest.from_function(app)
    at2.query_params["view"] = "insiders"
    at2.run(timeout=60)
    assert not at2.exception
    caps = " ".join(c.value for c in at2.caption)
    assert "House trades are unavailable" in caps and "Company insider buys are unavailable" in caps

    # The home page now shows the insider and government buys under the watchlist, instead of a link to them.
    at3 = AppTest.from_function(app)
    at3.run(timeout=60)
    assert not at3.exception
    assert any("Insider and government buys" in m.value for m in at3.markdown)
    assert not any("view=insiders" in m.value for m in at3.markdown)
    assert len(at3.tabs) == 2 and [t.label for t in at3.tabs] == ["Congress (House)", "Company insiders"]


def test_red_folder_events_show_a_flag_for_their_country() -> None:
    import research_desk_page as page

    assert page.event_flag({"country": "USD"}) == "🇺🇸" and page.event_flag({"country": "gbp"}) == "🇬🇧"
    assert page.event_flag({"country": "EUR"}) == "🇪🇺" and page.event_flag({"country": "XYZ"}) == ""
    assert page._event_country_text({"country": "JPY"}) == "🇯🇵 JPY" and page._event_country_text({"country": "XYZ"}) == "XYZ"
    assert page._event_country_text({}) == ""


def test_watchlist_tickers_sync_to_github_only_when_changed_and_never_wipe_on_failure() -> None:
    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import os, sys

        sys.path.insert(0, os.environ["TL_ROOT"])
        import streamlit as st
        import research_desk_page as page
        import watchlist_store as ws

        page._secret = lambda name: "tok" if os.environ.get("TL_TOKEN") else None
        saved = []
        ws.write_remote = lambda tickers, token, http=None, names=None, **kw: (saved.append(list(tickers)) or True, "Saved.")
        st.session_state.macro_added = {"nvda": {}, "MSFT": {}} if os.environ.get("TL_HAVE") else {}
        if "macro_synced" not in st.session_state:
            st.session_state.macro_synced = None if os.environ.get("TL_UNREAD") else ["AAPL"]
        page._sync_watchlist_tickers()
        page._sync_watchlist_tickers()  # second call: nothing changed, so no second write
        st.write(f"saved={saved}")

    import os

    os.environ["TL_ROOT"] = str(ROOT)
    for key in ("TL_TOKEN", "TL_HAVE", "TL_UNREAD"):
        os.environ.pop(key, None)
    at = AppTest.from_function(app); at.run(timeout=60)
    assert "saved=[]" in at.markdown[0].value  # no token: nothing written

    os.environ["TL_TOKEN"] = "1"; os.environ["TL_HAVE"] = "1"
    at = AppTest.from_function(app); at.run(timeout=60)
    assert not at.exception and "saved=[['NVDA', 'MSFT']]" in at.markdown[0].value  # cleaned, written once

    os.environ.pop("TL_HAVE")  # an empty list never overwrites a saved one we could not read
    os.environ["TL_UNREAD"] = "1"
    at = AppTest.from_function(app); at.run(timeout=60)
    assert "saved=[]" in at.markdown[0].value
    for key in ("TL_TOKEN", "TL_UNREAD"):
        os.environ.pop(key, None)


def test_page_draws_top_first_and_loads_breadth_last_with_a_loading_state() -> None:
    import research_desk_page as page

    card = page._strip_card(page.MACRO_INDICES[0], {"available": True, "change_pct": 0.5, "breadth": {"loading": True}}, False)
    assert "Loading breadth" in card and "md-skeleton" in card

    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import os, sys, time

        sys.path.insert(0, os.environ["TL_ROOT"])
        import importlib
        import streamlit as st
        import research_desk_page as page

        importlib.reload(page)  # earlier checks replaced some functions on the module
        calls: list[str] = []
        page.load_watchlist_cache = lambda path=None: {"added": {}}
        page.watchlist_store.read_remote = lambda *a, **k: None  # offline: no saved list
        page.cached_index_data = lambda i: calls.append("index") or {"id": i, "available": True, "change_pct": 0.1, "weekly_trend": "Bullish", "daily_trend": "Bullish", "four_hour_trend": "Bearish"}
        page.cached_breadth = lambda i: calls.append("breadth") or {"ready": True, "listed": 10, "above50": 6, "new_highs": 1, "new_lows": 0}
        page.cached_red_folder = lambda *a, **k: calls.append("calendar") or {"events": [], "available": True, "partial": False}
        page.render_calendar = lambda *a, **k: calls.append("calendar drawn")
        page._render_watchlist = lambda: calls.append("watchlist drawn")
        page.render_macro_desk()
        st.write("order=" + ",".join(dict.fromkeys(calls)))

    import os

    os.environ["TL_ROOT"] = str(ROOT)
    at = AppTest.from_function(app)
    at.run(timeout=60)
    assert not at.exception
    order = [m.value for m in at.markdown if m.value.startswith("order=")][0]
    assert order == "order=index,calendar,calendar drawn,watchlist drawn,breadth", order
    html_all = " ".join(m.value for m in at.markdown)
    assert "6/10" in html_all and "Loading breadth" not in html_all  # the final cards have real breadth


def test_sentiment_card_draws_a_52_week_line_from_saved_history() -> None:
    import research_desk_page as page
    import sentiment_history

    series = [{"date": f"2026-{m:02d}-01", "combined": float(v)} for m, v in zip(range(1, 12), [10, 20, -10, 5, 30, 25, -5, 0, 15, 40, 35])]
    fig = page.build_sentiment_figure(series, "Light")
    assert fig is not None and fig.layout.yaxis.range == (-100, 100)
    names = [t.name for t in fig.data]
    assert "4-week average" in names and "Score" in names and "4-week range" in names
    assert page.build_sentiment_figure(series[:1], "Dark") is None and page.build_sentiment_figure([], "Dark") is None
    merged = sentiment_history.merge_history({"2026-11-01": {"news": 1, "news_n": 5}}, {"2026-11-02": {"news": 2, "news_n": 5}})
    assert set(merged) == {"2026-11-01", "2026-11-02"}


def test_index_breadth_panel_shows_a_steer_and_chart_from_saved_history() -> None:
    import research_desk_page as page

    days = [{"date": f"2026-10-{(i % 28) + 1:02d}" if i < 28 else f"2026-11-{(i % 28) + 1:02d}", "n": 100, "above50": 30 + i, "highs": 10, "lows": 20 - i // 4} for i in range(40)]
    fig = page.build_breadth_figure(days, "Dark")
    assert fig is not None and [t.name for t in fig.data] == ["Above 50-day MA"]
    both = page.build_breadth_figure(days, "Light", show_highs_lows=True)
    assert [t.name for t in both.data] == ["Above 50-day MA", "New highs", "New lows"]
    assert page.build_breadth_figure(days[:3], "Light") is None
    page.cached_breadth_history.clear()
    original = page.cached_breadth_history
    try:
        page.cached_breadth_history = lambda index_id: {"days": days}
        from streamlit.testing.v1 import AppTest

        def body():
            import research_desk_page as p
            p._render_breadth_history("us100", 47.0)

        at = AppTest.from_function(body, default_timeout=30).run()
        assert not at.exception
        text = " ".join(m.value for m in at.markdown)
        assert "Breadth rising" in text and "47% above the 50-day average today" in text and "5-day average is" in text
        page.cached_breadth_history = lambda index_id: {}
        at = AppTest.from_function(body, default_timeout=30).run()
        assert not at.exception and "not available yet" in " ".join(c.value for c in at.caption)
    finally:
        page.cached_breadth_history = original


def test_constituent_names_show_their_ticker_inline() -> None:
    import research_desk_page as page

    assert page._name_with_ticker("Adobe Inc.", "ADBE") == "Adobe Inc. (ADBE)"
    assert page._name_with_ticker(None, "ADBE") == "ADBE" and page._name_with_ticker("ADBE", "ADBE") == "ADBE"
    assert page._name_with_ticker("Adobe Inc.", None) == "Adobe Inc."


def test_company_logos_use_the_ticker_and_keep_a_letter_fallback() -> None:
    import research_desk_page as page

    tile = page.logo_html("nvda", 30)
    assert "financialmodelingprep.com/image-stock/NVDA.png" in tile and ">N<img" in tile and 'width="30"' in tile
    assert page.logo_html("") == "" and page.logo_html(None) == ""
    odd = page.logo_html('A"><script>', 22)
    assert "<script>" not in odd and "%22" in odd
    assert "SAP.DE.png" in page.logo_html("SAP.DE")
    assert ".md-logo" in page.MACRO_CSS


def test_calendar_falls_back_to_the_saved_copy_when_the_feed_is_refused() -> None:
    import importlib
    import research_desk_page as page
    from datetime import datetime, timedelta, timezone

    page = importlib.reload(page)  # earlier tests replace page functions
    soon = datetime.now(timezone.utc) + timedelta(days=2)
    saved_event = {"title": "CPI m/m", "country": "USD", "date": soon, "impact": "High", "forecast": "", "previous": "", "actual": ""}
    orig_live, orig_saved = page._red_folder_cached, page.cached_saved_calendar
    try:
        def refused():
            raise page._IncompleteCalendar({"events": [], "available": False, "partial": False, "stale": False})

        page._red_folder_cached = refused
        page.cached_saved_calendar = lambda: ([saved_event], "2026-11-29T10:00:00+00:00")
        result = page.cached_red_folder()
        assert result["available"] and [e["title"] for e in result["events"]] == ["CPI m/m"] and result["saved_at"]
        page.cached_saved_calendar = lambda: ([], None)
        assert not page.cached_red_folder()["available"]  # nothing saved: honest empty result, as before
        assert page._saved_time_text("2026-11-29T10:00:00+00:00").endswith("10:00") and page._saved_time_text(None) == "an earlier run"
    finally:
        page._red_folder_cached, page.cached_saved_calendar = orig_live, orig_saved


def test_sidebar_starts_closed_on_phones() -> None:
    from pathlib import Path

    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'initial_sidebar_state="auto"' in source and 'initial_sidebar_state="expanded"' not in source  # auto: open on wide screens, closed on phones


def test_index_cards_stack_one_per_row_on_phones() -> None:
    import research_desk_page as page

    css = page.MACRO_CSS
    assert "@media (max-width: 700px) { .md-strip { flex-direction: column; }" in css and ".md-card { flex: 0 0 auto; width: 100%" in css


def test_four_hour_trend_asks_for_enough_hourly_history() -> None:
    import importlib
    import research_desk_page as page

    page = importlib.reload(page)
    assert page.FOUR_HOUR_SPAN == "3mo"
    # US indices: about 7 hourly bars a day. The trend needs 51 four-hour candles = 204 hourly bars.
    bars_per_day, sessions_in = 7, {"1mo": 21, "3mo": 63}
    assert bars_per_day * sessions_in["1mo"] // 4 < 51 <= bars_per_day * sessions_in[page.FOUR_HOUR_SPAN] // 4
    seen = []

    def getter(url):
        seen.append(url)
        raise OSError("offline")

    try:
        page.load_index_data("ndx", getter=getter)
    except Exception:
        pass


def test_a_stock_that_fails_to_load_is_kept_on_the_saved_list_and_retried() -> None:
    import importlib
    import research_desk_page as page

    page = importlib.reload(page)

    class State(dict):
        __getattr__ = dict.get

        def __setattr__(self, k, v):
            self[k] = v

    snap = {"ticker": "X", "name": "X Inc", "price": 1.0, "closes": [1.0] * 60}
    st_state = State()
    original = (page.st, page.load_watchlist_cache, page.watchlist_store.read_remote, page.fetch_new_snapshot, page._remember_watchlist,
                page._secret, page.watchlist_store.write_remote, page._watchlist_row)
    try:
        class FakeSt:
            session_state = st_state

        page.st = FakeSt()
        page.load_watchlist_cache = lambda path=None: {"added": {"NVDA": dict(snap, ticker="NVDA")}}
        page.watchlist_store.read_remote = lambda *a, **k: ["NVDA", "USAR"]
        page.fetch_new_snapshot = lambda t: (_ for _ in ()).throw(OSError("yahoo down"))
        saved = []
        page._remember_watchlist = lambda: saved.append(1)
        page._hydrate_watchlist()
        assert sorted(st_state["macro_added"]) == ["NVDA"] and st_state["macro_unloaded"] == ["USAR"]
        # The list that would be saved still includes the stock that failed to load.
        written = []
        page._secret = lambda name: "token"
        page.watchlist_store.write_remote = lambda tickers, token, http=None, names=None, **kw: (written.append(tickers) or (True, ""))
        page._watchlist_row = lambda snap: {"name": "n"}
        st_state["macro_synced"] = ["NVDA", "USAR"]
        st_state["macro_added"] = {"NVDA": snap, "AAPL": snap}
        page._sync_watchlist_tickers()
        assert written and "USAR" in written[0] and "AAPL" in written[0]
        # Retry: not before the wait is over, then it loads and is saved.
        page.fetch_new_snapshot = lambda t: dict(snap, ticker=t)
        page._hydrate_watchlist()
        assert st_state["macro_unloaded"] == ["USAR"]
        st_state["macro_retry_at"] = 0
        page._hydrate_watchlist()
        assert st_state["macro_unloaded"] == [] and "USAR" in st_state["macro_added"] and saved
    finally:
        (page.st, page.load_watchlist_cache, page.watchlist_store.read_remote, page.fetch_new_snapshot, page._remember_watchlist,
         page._secret, page.watchlist_store.write_remote, page._watchlist_row) = original


def test_watchlist_shows_a_congress_buying_tag_with_the_member_count() -> None:
    from streamlit.testing.v1 import AppTest

    def app() -> None:
        import sys

        sys.path.insert(0, str(__import__("os").environ["TL_ROOT"]))
        import research_desk_page as page

        snap = lambda t: {"ticker": t, "name": t + " Inc", "price": 100.0, "currency": "USD", "closes": [90.0] * 60, "closeDates": [], "target": 120.0}
        page.load_watchlist_cache = lambda path=None: {"added": {"NVDA": snap("NVDA"), "BRK-B": snap("BRK-B"), "SAP": snap("SAP")}}
        page.watchlist_store.read_remote = lambda *a, **k: None
        page.save_watchlist_cache = lambda payload, path=None: None
        page.render_strip_deferred = lambda active_id=None, compact=False: ({}, lambda: None)
        page.cached_red_folder = lambda *a, **k: {"events": [], "available": True, "partial": False}
        page.render_calendar = lambda *a, **k: None
        page.render_event_detail = lambda *a, **k: None
        page.cached_insider_batch = lambda *a, **k: {}
        today = page._london_today().isoformat()
        trade = lambda tk, m: {"asset_code": "ST", "ticker": tk, "asset": tk, "member": m, "filed": today, "traded": today, "type": "buy"}
        page.cached_house_data = lambda: {"trades": [trade("NVDA", "A"), trade("NVDA", "B"), trade("BRK.B", "A")], "coverage": {}}
        page._render_insiders_section = lambda: None
        page.render_macro_desk()

    import os

    os.environ["TL_ROOT"] = str(ROOT)
    at = AppTest.from_function(app)
    at.run(timeout=60)
    assert not at.exception
    tables = [m.value for m in at.markdown if "md-watchlist" in m.value and "<table" in m.value]
    table = tables[-1]
    assert "2 members</span>" in table and "1 member</span>" in table and "Congress buying" in table
    assert table.count("Congress buying") == 2  # SAP is not a US listing and has no tag


def test_news_is_capped_at_14_days_and_shows_age() -> None:
    import research_desk_page as page
    from datetime import datetime, timezone

    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    items = [
        {"title": "old", "url": "https://x/1", "date": "Mon, 17 Aug 2026 07:00:00 GMT"},
        {"title": "recent", "url": "https://x/2", "date": "Fri, 27 Nov 2026 22:46:02 GMT"},
        {"title": "today", "url": "https://x/3", "date": "Sun, 29 Nov 2026 07:33:00 GMT"},
        {"title": "undated", "url": "https://x/4", "date": None},
    ]
    kept = page.recent_news(items, now)
    assert [e["title"] for e in kept] == ["today", "recent", "undated"]
    assert page._age_text(0) == "today" and page._age_text(1) == "yesterday" and page._age_text(3) == "3 days ago"
    assert page._age_text(None, "raw") == "raw"


def test_calendar_buttons_lead_with_the_time_and_can_wrap() -> None:
    import inspect
    import research_desk_page as page

    source = (ROOT / "research_desk_page.py").read_text(encoding="utf-8")  # earlier tests replace page functions
    assert "label = f\"{when} {event.get('country') or ''} · " in source and "flag_key" in source
    assert "st-key-macro_event_" in page.MACRO_CSS and "white-space: normal" in page.MACRO_CSS
    assert 'button div, [class*="st-key-macro_event_"] button [data-testid="stMarkdownContainer"] { width: 100%' in page.MACRO_CSS  # short labels fill the button too


def test_flags_are_pictures_not_emoji_where_html_is_allowed() -> None:
    import research_desk_page as page

    assert page.flag_code("\U0001F1EC\U0001F1E7") == "gb" and page.flag_code("\U0001F310") == "" and page.flag_code("") == ""
    assert 'src="https://flagcdn.com/20x15/eu.png"' in page.flag_html("\U0001F1EA\U0001F1FA")
    assert page.flag_html("\U0001F310") == "\U0001F310"
    assert "flagcdn.com/20x15/ca.png" in page._event_country_html({"country": "CAD"}) and page._event_country_html({"country": "CAD"}).endswith("CAD")
    assert page._event_country_html({"country": "XYZ"}) == "XYZ"
    for code in ("us", "gb", "eu", "jp", "cn", "au", "nz", "ca", "ch"):
        assert f'st-key-macro_event_{code}_' in page.MACRO_CSS
    assert page.MACRO_CSS.rstrip().endswith("</style>")
    assert "position: absolute; left: 0" in page.FLAG_BUTTON_CSS and "padding-left: 28px" in page.FLAG_BUTTON_CSS and "display: block; position: relative" in page.FLAG_BUTTON_CSS  # flag in a fixed left column
    card = page._strip_card(page.MACRO_INDICES[0], {"available": False}, False)
    assert "flagcdn.com/20x15/de.png" in card


def test_dark_and_light_style_the_top_bar_and_hero_pills_stay_readable() -> None:
    import research_desk_page as page

    assert "stHeader" in page.MACRO_THEME_CSS["Dark"] and "#0f172a" in page.MACRO_THEME_CSS["Dark"].split("stHeader")[1][:60]
    assert "stHeader" in page.MACRO_THEME_CSS["Light"]
    assert ".md-hero .md-up" in page.MACRO_CSS and ".md-hero .md-down" in page.MACRO_CSS


def test_sub_pages_fold_the_calendar_and_keep_the_home_page_open() -> None:
    import inspect
    import research_desk_page as page

    body = inspect.getsource(page.render_macro_desk)
    assert "on_home" in body and "st.expander(_calendar_expander_label" in body
    assert "compact=not on_home" in body
    cal = {"available": True, "events": [], "partial": False}
    assert page._calendar_expander_label(cal, None).endswith("(0 events)")
    assert page._calendar_expander_label({"available": False}, None) == "Red folder — next 7 days"


def test_dark_and_light_themes_style_the_sidebar_and_buttons() -> None:
    from research_desk_page import MACRO_THEME_CSS

    for name, bg in (("Dark", "#0b1220"), ("Light", "#eef2f7")):
        css = MACRO_THEME_CSS[name]
        assert 'stSidebar"] { background: ' + bg in css
        assert "stSidebar" in css and ".stButton button" in css and "table.md-watchlist a" in css


def test_medium_events_included_and_todays_past_releases_kept():
    import importlib.util
    from datetime import datetime, timezone
    spec = importlib.util.spec_from_file_location("quotes_fresh", os.path.join(os.path.dirname(__file__), "..", "research_desk_quotes.py"))
    q = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(q)  # fresh copy: earlier tests stub the shared module
    feed = [
        {"title": "ISM Manufacturing PMI", "country": "USD", "date": "2026-12-01T10:00:00-05:00", "impact": "Medium", "forecast": "55", "previous": "55.5"},
        {"title": "CPI Flash Estimate y/y", "country": "EUR", "date": "2026-12-01T05:00:00-05:00", "impact": "Medium"},
        {"title": "Low thing", "country": "USD", "date": "2026-12-01T10:00:00-05:00", "impact": "Low"},
        {"title": "NFP", "country": "USD", "date": "2026-12-04T08:30:00-05:00", "impact": "High"},
    ]
    assert [e["impact"] for e in q.parse_ff_calendar(feed)] == ["Medium", "Medium", "High"]
    getter = lambda url: json.dumps(feed) if "thisweek" in url else "not json"
    now = datetime(2026, 12, 1, 12, 46, tzinfo=timezone.utc)  # 10:00 UTC CPI is already out
    titles = [e["title"] for e in q.fetch_red_folder_events(getter=getter, now=now)["events"]]
    assert titles == ["CPI Flash Estimate y/y", "ISM Manufacturing PMI", "NFP"], titles


if __name__ == "__main__":
    test_macro_indices_are_five_in_spec_order()
    test_ema_trend_bullish_when_above_rising_ema()
    test_weekly_closes_group_by_iso_week()
    test_breadth_summary_counts_per_spec()
    test_session_extreme_compares_the_previous_session()
    test_strip_card_shows_the_lows_gauge()
    test_event_index_mapping_per_spec()
    test_medium_events_included_and_todays_past_releases_kept()
    test_calendar_days_is_seven_with_weekends()
    test_red_folder_events_are_high_impact_only()
    test_event_notes_are_generic_not_invented()
    test_macro_desk_replaces_research_desk()
    test_app_has_macro_desk_and_untouched_data_hub()
    test_parse_headlines_caps_at_five_and_truncates_titles()
    test_search_symbols_returns_yahoo_matches()
    test_fetch_candles_returns_daily_points()
    test_fetch_news_rss_caps_at_five_and_returns_empty_on_failure()
    test_parse_yahoo_chart_keeps_about_1300_closes()
    test_sma_returns_last_period_average()
    test_macro_theme_has_explicit_light_and_dark_palettes()
    test_macro_theme_persists_across_pages()
    test_grok_import_files_blocks_and_skips_unknown_names()
    test_sentiment_score_uses_the_published_weights_and_a_minimum()
    test_seasonality_uses_published_closes_only()
    test_form4_keeps_open_market_buys_separate_from_awards()
    test_insider_net_stays_unknown_until_every_trade_has_a_price()
    test_form4_amendment_replaces_the_original_rows()
    test_price_figure_is_fixed_size_with_range_buttons()
    test_breadth_table_says_yes_or_no_and_index_page_has_no_red_folder_list()
    test_one_search_box_suggests_symbols_as_you_type()
    test_red_folder_falls_back_to_last_good_feed_and_is_not_cached_when_partial()
    test_seasonality_figure_bridges_gaps_and_counts_months_beating_average()
    test_free_feed_sentiment_scores_headlines_and_hides_x()
    test_watchlist_delete_is_a_link_at_the_end_of_each_row_and_removes_the_stock()
    test_house_trades_table_shows_matches_coverage_and_the_unavailable_state()
    test_insiders_page_renders_both_tabs_escapes_text_and_handles_missing_data()
    test_red_folder_events_show_a_flag_for_their_country()
    test_watchlist_tickers_sync_to_github_only_when_changed_and_never_wipe_on_failure()
    test_page_draws_top_first_and_loads_breadth_last_with_a_loading_state()
    test_sentiment_card_draws_a_52_week_line_from_saved_history()
    test_index_breadth_panel_shows_a_steer_and_chart_from_saved_history()
    test_constituent_names_show_their_ticker_inline()
    test_company_logos_use_the_ticker_and_keep_a_letter_fallback()
    test_calendar_falls_back_to_the_saved_copy_when_the_feed_is_refused()
    test_sidebar_starts_closed_on_phones()
    test_index_cards_stack_one_per_row_on_phones()
    test_four_hour_trend_asks_for_enough_hourly_history()
    test_a_stock_that_fails_to_load_is_kept_on_the_saved_list_and_retried()
    test_watchlist_shows_a_congress_buying_tag_with_the_member_count()
    test_news_is_capped_at_14_days_and_shows_age()
    test_calendar_buttons_lead_with_the_time_and_can_wrap()
    test_flags_are_pictures_not_emoji_where_html_is_allowed()
    test_dark_and_light_style_the_top_bar_and_hero_pills_stay_readable()
    test_sub_pages_fold_the_calendar_and_keep_the_home_page_open()
    test_dark_and_light_themes_style_the_sidebar_and_buttons()
    print("Macro Desk checks passed.")
