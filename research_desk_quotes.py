"""Fetch a new watchlist name from the same public pages the research desk uses.

Yahoo Finance supplies the quote and daily closes. Stock Analysis supplies the
valuation and short-interest statistics when that page publishes them. A missing
field stays missing. Nothing here is estimated. It also reads Forex Factory's
free weekly calendar JSON for high-impact (red-folder) events.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo
import copy
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (compatible; ResearchDesk/1.0)"
TICKER_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.^=-]{0,14}$")
_SUFFIX = {"T": 1e12, "B": 1e9, "M": 1e6, "K": 1e3}
_MARKETS = {"DE": "etr", "MC": "bme", "PA": "epa"}


class QuoteError(ValueError):
    """A ticker could not be added. The message is safe to show on the page."""


def normalize_ticker(raw: str) -> str:
    ticker = (raw or "").strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        raise QuoteError("Enter a Yahoo symbol such as AAPL, using letters, numbers, and . ^ = -.")
    return ticker


def number_value(raw: str | None) -> float | None:
    """Same reading rules as research-desk/lib/parsing.ts ``numberValue``."""
    if raw is None:
        return None
    text = raw.strip()
    if not text or re.fullmatch(r"n/a|--|—|-", text, flags=re.IGNORECASE):
        return None
    cleaned = re.sub(r"[$,%+\s]", "", text)
    match = re.fullmatch(r"(-?[\d.]+)([TBMK])?", cleaned, flags=re.IGNORECASE)
    if not match:
        return None
    suffix = _SUFFIX.get((match.group(2) or "").upper(), 1)
    try:
        value = float(match.group(1)) * suffix
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


def _text_only(raw: str) -> str:
    text = re.sub(r"<!--[\s\S]*?-->", "", raw)
    text = re.sub(r"<[^>]*>", " ", text)
    for src, dst in (
        ("&amp;", "&"),
        ("&nbsp;", " "),
        ("&#160;", " "),
        ("&#39;", "'"),
        ("&apos;", "'"),
        ("&quot;", '"'),
    ):
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def table_rows(html: str) -> list[list[dict[str, str]]]:
    """Same row split as research-desk/lib/parsing.ts ``tableRows``."""
    cleaned = re.sub(r"<!--[\s\S]*?-->", "", html)
    rows: list[list[dict[str, str]]] = []
    for row in re.finditer(r"<tr\b[^>]*>([\s\S]*?)</tr>", cleaned, flags=re.IGNORECASE):
        cells = []
        for cell in re.finditer(r"<t[dh]\b([^>]*)>([\s\S]*?)</t[dh]>", row.group(1), flags=re.IGNORECASE):
            cells.append({"text": _text_only(cell.group(2)), "raw": cell.group(1) + ">" + cell.group(2)})
        if cells:
            rows.append(cells)
    return rows


def _cell_number(cell: dict[str, str] | None) -> float | None:
    if not cell:
        return None
    titled = re.search(r'title="([^"]+)"', cell.get("raw") or "")
    if titled:
        value = number_value(titled.group(1))
        if value is not None:
            return value
    return number_value(cell.get("text"))


def parse_statistics_html(html: str) -> dict:
    rows = table_rows(html)
    values = {row[0]["text"].strip(): row[1] for row in rows if len(row) == 2}
    if "Market Cap" not in values or "Shares Outstanding" not in values:
        raise RuntimeError("Statistics not available for this ticker")

    def val(*labels: str) -> float | None:
        for label in labels:
            if label in values:
                return _cell_number(values[label])
        return None

    consensus = values.get("Analyst Consensus")
    earnings = values.get("Earnings Date")
    return {
        "marketCap": val("Market Cap"),
        "target": val("Price Target"),
        "eps": val("Earnings Per Share (EPS)", "Earnings Per Share", "Loss Per Share"),
        "forwardPE": val("Forward PE"),
        "analystCount": val("Analyst Count"),
        "consensus": None if consensus is None else consensus["text"],
        "epsGrowth": val("EPS Growth Forecast (3Y)"),
        "float": val("Float"),
        "sharesOutstanding": val("Shares Outstanding"),
        "shortShares": val("Short Interest"),
        "shortPrevious": val("Short Previous Month"),
        "shortFloatPct": val("Short % of Float"),
        "daysToCover": val("Short Ratio (days to cover)"),
        "averageVolume": val("Average Volume (20 Days)"),
        "earningsDate": None if earnings is None else earnings["text"],
        "revenue": val("Revenue"),
        "freeCashFlow": val("Free Cash Flow"),
        "cash": val("Cash & Cash Equivalents"),
        "totalDebt": val("Total Debt"),
        "shareChangeYoY": val("Shares Change (YoY)"),
        "institutionalPct": val("Owned by Institutions (%)"),
    }


def parse_forecast_html(html: str) -> dict:
    rows = table_rows(html)
    header = next((i for i, row in enumerate(rows) if row and row[0]["text"] == "Target" and len(row) > 2 and row[1]["text"] == "Low" and row[2]["text"] == "Average"), -1)
    if header < 0 or header + 1 >= len(rows):
        raise RuntimeError("Analyst target range unavailable")
    row = rows[header + 1]
    if not row or row[0]["text"] != "Price" or len(row) < 5:
        raise RuntimeError("Analyst target range unavailable")
    return {
        "targetLow": _cell_number(row[1]),
        "target": _cell_number(row[2]),
        "targetMedian": _cell_number(row[3]),
        "targetHigh": _cell_number(row[4]),
    }


_HEADLINE_RE = re.compile(
    r'<h3\b[^>]*>\s*<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>\s*</h3>([\s\S]*?)(?=<h3\b|$)',
    flags=re.IGNORECASE,
)
_HEADLINE_DATE_RE = re.compile(r'title="(\d{4}-\d\d-\d\dT[^"<>]+|[A-Za-z]{3} \d{1,2}, \d{4}[^"<>]*)"')


def parse_headlines(html: str) -> dict:
    """Same headline split as research-desk/lib/research-data.ts ``parseHeadlines``."""
    headlines: list[dict] = []
    for match in _HEADLINE_RE.finditer(html):
        words = _text_only(match.group(2)).split(" ")
        title = " ".join(words[:20]) + ("…" if len(words) > 20 else "")
        url = urllib.parse.urljoin("https://stockanalysis.com", match.group(1))
        if not url.startswith("https://") or "transcripts" in url:
            continue
        date_match = _HEADLINE_DATE_RE.search(match.group(3))
        headlines.append({"title": title, "url": url, "date": date_match.group(1) if date_match else None})
        if len(headlines) >= 5:
            break
    return {"headlines": headlines}


def parse_insider(html: str) -> dict:
    """Same insider-trade rows as research-desk/lib/research-data.ts ``parseInsider``."""
    trades: list[dict] = []
    for row in table_rows(html):
        cells = [cell["text"].strip() for cell in row]
        if len(cells) < 4:
            continue
        date = cells[0]
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
            continue
        type_raw = (cells[2] or cells[1] or "").lower()
        if "buy" in type_raw or "purchase" in type_raw:
            trade_type = "buy"
        elif "sell" in type_raw or "sale" in type_raw:
            trade_type = "sell"
        else:
            trade_type = "other"
        # Heuristic table layout: date, insider, transaction, shares, price, value.
        shares = number_value(cells[3])
        price = number_value(cells[4]) if len(cells) > 4 else None
        value = number_value(cells[5]) if len(cells) > 5 else None
        if not shares and not price and not value:
            continue
        trades.append({"date": date, "insider": cells[1] or "Insider", "type": trade_type, "shares": shares, "price": price, "value": value})
        if len(trades) >= 10:
            break
    if not trades:
        raise RuntimeError("Insider trades unavailable for this ticker")
    return {"insiderTrades": trades}


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def parse_yahoo_chart(body: str, ticker: str) -> dict:
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ticker not found or quote unavailable") from exc
    result = (payload.get("chart") or {}).get("result") or []
    chart = result[0] if result else None
    meta = (chart or {}).get("meta") or {}
    price = _finite(meta.get("regularMarketPrice"))
    if not chart or price is None:
        raise RuntimeError("Ticker not found or quote unavailable")
    quote = ((chart.get("indicators") or {}).get("quote") or [{}])[0]
    closes_raw = quote.get("close") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    volumes = quote.get("volume") or []
    points = []
    for index, stamp in enumerate(chart.get("timestamp") or []):
        close = _finite(closes_raw[index] if index < len(closes_raw) else None)
        if close is None:
            continue
        high = _finite(highs[index] if index < len(highs) else None)
        low = _finite(lows[index] if index < len(lows) else None)
        volume = _finite(volumes[index] if index < len(volumes) else None)
        when = datetime.fromtimestamp(int(stamp), timezone.utc).date().isoformat()
        points.append({"date": when, "close": close, "high": high if high is not None else close, "low": low if low is not None else close, "volume": volume})
    recent = points[-1300:]
    volume_window = [point["volume"] for point in points[-21:-1] if point["volume"] is not None]
    average_volume = sum(volume_window) / len(volume_window) if len(volume_window) >= 10 else None
    change = _finite(meta.get("regularMarketChangePercent"))
    if change is None and len(points) > 1 and points[-2]["close"] > 0:
        change = (price / points[-2]["close"] - 1) * 100
    quote_at = None
    if _finite(meta.get("regularMarketTime")) is not None:
        quote_at = datetime.fromtimestamp(int(meta["regularMarketTime"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    parsed = {
        "name": meta.get("longName") or meta.get("shortName") or ticker,
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName"),
        "instrumentType": meta.get("instrumentType"),
        "price": price,
        "changePct": change,
        "quoteAt": quote_at,
        "high52": _finite(meta.get("fiftyTwoWeekHigh")),
        "low52": _finite(meta.get("fiftyTwoWeekLow")),
        "volume": _finite(meta.get("regularMarketVolume")),
        "closes": [point["close"] for point in recent],
        "closeDates": [point["date"] for point in recent],
    }
    if average_volume is not None:
        parsed["averageVolume"] = average_volume
    return parsed


def fetch_text(url: str, timeout: int = 16) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RuntimeError("Provider rate limit; try again later") from exc
        if exc.code == 403:
            raise RuntimeError("Provider blocked this request") from exc
        raise RuntimeError(f"Provider returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Feed could not be reached; try again later") from exc
    if len(body) < 100:
        raise RuntimeError("Provider returned an incomplete response")
    return body


def search_symbols(query: str, getter=None) -> list[dict]:
    """Company-name / symbol search via Yahoo's public symbol search.

    Returns a list of ``{"symbol", "name", "exchange"}`` with upper-cased
    symbols. Returns [] on any bad response and never raises.
    """
    text = (query or "").strip()
    if not text:
        return []
    get = getter or fetch_text
    url = f"https://query1.finance.yahoo.com/v1/finance/search?q={urllib.parse.quote(text)}&quotesCount=8&newsCount=0"
    try:
        payload = json.loads(get(url))
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    results: list[dict] = []
    for quote in (payload.get("quotes") or [])[:8]:
        if not isinstance(quote, dict):
            continue
        symbol = str(quote.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        name = quote.get("shortname") or quote.get("longname") or ""
        exchange = quote.get("exchange") or quote.get("exchDisp") or ""
        results.append({"symbol": symbol, "name": str(name), "exchange": str(exchange)})
    return results


def _rss_field(item: str, name: str) -> str:
    """One RSS field value, with CDATA unwrapped and entities decoded."""
    match = re.search(rf"<{name}\b[^>]*>([\s\S]*?)</{name}>", item, flags=re.IGNORECASE)
    if not match:
        return ""
    text = match.group(1).strip()
    text = re.sub(r"<!\[CDATA\[([\s\S]*?)\]\]>", r"\1", text)
    for src, dst in (
        ("&amp;", "&"),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&quot;", '"'),
        ("&#39;", "'"),
        ("&apos;", "'"),
        ("&nbsp;", " "),
    ):
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def _rss_tag_attr(item: str, tag: str, attr: str) -> str:
    """The ``attr`` value of the first ``<tag ... attr="...">`` in an RSS item."""
    match = re.search(
        rf"<{re.escape(tag)}\b[^>]*\b{re.escape(attr)}\s*=\s*\"([^\"]+)\"",
        item,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else ""


def _rss_image(item: str) -> str | None:
    """A real thumbnail for an RSS item, where the feed supplies one.

    Google News RSS rarely supplies a thumbnail, so this also accepts a
    media enclosure / media content image and an <img> in the description.
    Returns None when the feed supplies no image; callers fall back to the
    publisher's favicon instead of inventing an image.
    """
    for tag in ("media:thumbnail", "media:content"):
        url = _rss_tag_attr(item, tag, "url")
        if url.startswith("http"):
            if tag == "media:content":
                kind = _rss_tag_attr(item, tag, "type")
                if kind and not kind.lower().startswith("image/"):
                    continue
            return url
    enclosure = re.search(
        r"<enclosure\b[^>]*>", item, flags=re.IGNORECASE
    )
    if enclosure:
        kind = _rss_tag_attr(enclosure.group(0), "enclosure", "type")
        url = _rss_tag_attr(enclosure.group(0), "enclosure", "url")
        if url.startswith("http") and kind.lower().startswith("image/"):
            return url
    description = _rss_field(item, "description")
    img = re.search(r"<img\b[^>]*\bsrc\s*=\s*\"([^\"]+)\"", description, flags=re.IGNORECASE)
    if img and img.group(1).startswith("http"):
        return img.group(1)
    return None


def _rss_source(item: str) -> dict[str, str | None]:
    """Publisher name and URL from an RSS item's <source> tag, if present."""
    match = re.search(
        r"<source\b[^>]*>([\s\S]*?)</source>", item, flags=re.IGNORECASE
    )
    if not match:
        return {"name": None, "url": None}
    name = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", match.group(1))).strip() or None
    url = _rss_tag_attr(match.group(0), "source", "url") or None
    return {"name": name, "url": url}


def favicon_url(source_url: str | None) -> str | None:
    """Google's favicon service URL for a publisher's domain, or None.

    This is the publisher's own favicon, fetched by domain — not a stock
    photo and not an image invented for the story.
    """
    if not source_url:
        return None
    try:
        domain = urllib.parse.urlparse(source_url).netloc
    except Exception:
        return None
    if not domain:
        return None
    return f"https://www.google.com/s2/favicons?domain={urllib.parse.quote(domain)}&sz=64"


def fetch_news_rss(query: str, getter=None) -> list[dict]:
    """Google News RSS headlines for a query, up to 5.

    Returns a list of ``{"title", "url", "date", "image", "source",
    "source_url", "favicon"}``. ``image`` is a real thumbnail from the
    feed (media thumbnail / enclosure / description image) where the feed
    supplies one, else None — in that case ``favicon`` is the publisher's
    favicon for the small thumbnail slot. Returns [] on failure and never
    raises.
    """
    text = (query or "").strip()
    if not text:
        return []
    get = getter or fetch_text
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote(text)}&hl=en-GB&gl=GB&ceid=GB:en"
    try:
        body = get(url)
    except Exception:
        return []
    items: list[dict] = []
    try:
        for match in re.finditer(r"<item\b[^>]*>([\s\S]*?)</item>", body, flags=re.IGNORECASE):
            item = match.group(1)
            title = _rss_field(item, "title")
            link = _rss_field(item, "link")
            date = _rss_field(item, "pubDate")
            if not title or not link:
                continue
            source = _rss_source(item)
            items.append(
                {
                    "title": title,
                    "url": link,
                    "date": date or None,
                    "image": _rss_image(item),
                    "source": source["name"],
                    "source_url": source["url"],
                    "favicon": favicon_url(source["url"]),
                }
            )
            if len(items) >= 5:
                break
    except Exception:
        return []
    return items


def _equity_base(ticker: str) -> str:
    foreign = re.fullmatch(r"(.+)\.(DE|MC|PA)", ticker)
    if foreign:
        return f"https://stockanalysis.com/quote/{_MARKETS[foreign.group(2)]}/{urllib.parse.quote(foreign.group(1))}"
    return f"https://stockanalysis.com/stocks/{urllib.parse.quote(ticker.lower())}"


def _apply_source(snapshot: dict, key: str, name: str, url: str, parser, getter) -> None:
    now = snapshot["attemptedAt"]
    try:
        parsed = parser(getter(url))
    except Exception as exc:
        message = str(exc).strip() or "Source unavailable"
        if re.search(r"internal error|fetch failed|network|connection|timeout|aborted", message, flags=re.IGNORECASE):
            message = "Feed could not be reached; try again later"
        snapshot["sources"][key] = {"name": name, "url": url, "error": message[:180]}
        return
    for field, value in parsed.items():
        if value is not None:
            snapshot[field] = value
    snapshot["sources"][key] = {"name": name, "url": url, "fetchedAt": now}


def yahoo_chart_url(ticker: str, span: str = "5y", interval: str = "1d") -> str:
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}?interval={interval}&range={span}"


def _parse_yahoo_candles(body: str) -> list[dict]:
    """Candles from a Yahoo chart payload: date/close/high/low, finite closes only."""
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ticker not found or quote unavailable") from exc
    result = (payload.get("chart") or {}).get("result") or []
    chart = result[0] if result else None
    if not chart:
        raise RuntimeError("Ticker not found or quote unavailable")
    quote = ((chart.get("indicators") or {}).get("quote") or [{}])[0]
    closes_raw = quote.get("close") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    candles: list[dict] = []
    for index, stamp in enumerate(chart.get("timestamp") or []):
        close = _finite(closes_raw[index] if index < len(closes_raw) else None)
        if close is None:
            continue
        high = _finite(highs[index] if index < len(highs) else None)
        low = _finite(lows[index] if index < len(lows) else None)
        candles.append({
            "date": datetime.fromtimestamp(int(stamp), timezone.utc).date().isoformat(),
            "close": close,
            "high": high if high is not None else close,
            "low": low if low is not None else close,
        })
    candles.sort(key=lambda candle: candle["date"])
    return candles


def fetch_candles(symbol: str, interval: str = "1d", span: str = "5y", getter=None) -> list[dict]:
    """Candles for one symbol, for the macro daily/weekly/4-hour trends.

    Returns a list of ``{"date", "close", "high", "low"}`` sorted by date,
    with finite closes only. Raises QuoteError when Yahoo does not return
    a price, like ``fetch_trend_snapshot``.
    """
    ticker = normalize_ticker(symbol)
    get = getter or fetch_text
    url = yahoo_chart_url(ticker, span, interval)
    try:
        candles = _parse_yahoo_candles(get(url))
    except Exception as exc:
        message = str(exc).strip()
        if message.startswith("Provider") or message.startswith("Feed"):
            raise QuoteError(f"{ticker}: {message}") from exc
        raise QuoteError(f"{ticker} did not return a price from Yahoo Finance.") from exc
    if not candles:
        raise QuoteError(f"{ticker} did not return a price from Yahoo Finance.")
    return candles


def fetch_trend_snapshot(raw: str, getter=None, span: str = "6mo") -> dict:
    """Daily closes for one symbol. Raises QuoteError when Yahoo does not return a price."""
    ticker = normalize_ticker(raw)
    get = getter or fetch_text
    quote_url = yahoo_chart_url(ticker, span)
    try:
        parsed = parse_yahoo_chart(get(quote_url), ticker)
    except Exception as exc:
        message = str(exc).strip()
        if message.startswith("Provider") or message.startswith("Feed"):
            raise QuoteError(f"{ticker}: {message}") from exc
        raise QuoteError(f"{ticker} did not return a price from Yahoo Finance.") from exc
    parsed["ticker"] = ticker
    return parsed


def refresh_quote(snapshot: dict, getter=None) -> dict:
    """Replace the quote on a copy of ``snapshot``. Other stored fields stay as they are.

    Yahoo Finance supplies the price, session change, and daily closes. Analyst
    targets, EPS, short interest, and borrow fields are left untouched. Raises
    QuoteError when Yahoo does not return a price, in which case the caller
    should keep the previous snapshot.
    """
    ticker = normalize_ticker(str(snapshot.get("ticker") or ""))
    get = getter or fetch_text
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    quote_url = yahoo_chart_url(ticker)
    try:
        parsed = parse_yahoo_chart(get(quote_url), ticker)
    except Exception as exc:
        message = str(exc).strip()
        if message.startswith("Provider") or message.startswith("Feed"):
            raise QuoteError(f"{ticker}: {message}") from exc
        raise QuoteError(f"{ticker} did not return a price from Yahoo Finance. The stored price was kept.") from exc
    updated = copy.deepcopy(snapshot)
    for field, value in parsed.items():
        if value is not None:
            updated[field] = value
    updated["ticker"] = ticker
    volume = updated.get("volume")
    average = updated.get("averageVolume")
    if isinstance(volume, (int, float)) and isinstance(average, (int, float)) and not isinstance(volume, bool) and not isinstance(average, bool) and average:
        updated["relativeVolume"] = volume / average
    sources = updated.get("sources")
    if not isinstance(sources, dict):
        sources = {}
        updated["sources"] = sources
    sources["quote"] = {"name": "Yahoo Finance", "url": quote_url, "fetchedAt": now, "asOf": updated.get("quoteAt")}
    updated["quoteFetchedAt"] = now
    return updated


def fetch_new_snapshot(raw: str, getter=None) -> dict:
    """Return a snapshot for one new ticker. Raises QuoteError when the price is missing."""
    ticker = normalize_ticker(raw)
    get = getter or fetch_text
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    quote_url = yahoo_chart_url(ticker)
    snapshot: dict = {"ticker": ticker, "name": ticker, "sources": {}, "attemptedAt": now, "origin": "fetched"}
    try:
        snapshot.update(parse_yahoo_chart(get(quote_url), ticker))
    except Exception as exc:
        message = str(exc).strip()
        if message.startswith("Provider") or message.startswith("Feed"):
            raise QuoteError(message) from exc
        raise QuoteError("That ticker did not return a price from Yahoo Finance, so it was not added.") from exc
    snapshot["sources"]["quote"] = {"name": "Yahoo Finance", "url": quote_url, "fetchedAt": now, "asOf": snapshot.get("quoteAt")}
    base = _equity_base(ticker)
    _apply_source(snapshot, "stats", "Stock Analysis", f"{base}/statistics/", parse_statistics_html, get)
    _apply_source(snapshot, "forecast", "Stock Analysis · analyst consensus", f"{base}/forecast/", parse_forecast_html, get)
    _apply_source(snapshot, "news", "Stock Analysis · news", f"{base}/news/", parse_headlines, get)
    _apply_source(snapshot, "insider", "Stock Analysis · insider trading", f"{base}/insider-trading/", parse_insider, get)
    volume = snapshot.get("volume")
    average = snapshot.get("averageVolume")
    if isinstance(volume, (int, float)) and isinstance(average, (int, float)) and not isinstance(volume, bool) and average:
        snapshot["relativeVolume"] = volume / average
    return snapshot


# --- Red-folder (high-impact) economic calendar ---------------------------
# Forex Factory's free, keyless weekly calendar JSON, served from its
# faireconomy CDN — the "red folder" calendar traders mean by red-folder
# news. Two feeds cover this week (Sunday–Saturday) and next week, so the
# next 7 days are covered even late in the week; a feed that fails is
# skipped rather than failing the whole calendar. Times in the feed carry
# a US Eastern offset. The feed is rate-limited (roughly 2 downloads per
# 5 minutes), so callers should cache the result — the page caches it
# for an hour.
FF_CALENDAR_URLS: tuple[str, str] = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
)
FF_CALENDAR_SOURCE = "Forex Factory economic calendar"


def parse_ff_calendar(payload: object) -> list[dict]:
    """High (red) and Medium (orange) impact events from a Forex Factory calendar JSON payload.

    Returns ``{"title", "country", "date", "impact", "forecast",
    "previous", "actual"}`` with ``date`` an aware datetime and ``impact``
    kept as published. Only ``impact == "High"`` events are returned —
    the red folder. Anything unreadable is skipped, never invented.
    """
    events: list[dict] = []
    if not isinstance(payload, list):
        return []
    for item in payload:
        if not isinstance(item, dict):
            continue
        impact = str(item.get("impact") or "").strip()
        if impact not in ("High", "Medium"):
            continue
        title = str(item.get("title") or "").strip()
        country = str(item.get("country") or "").strip().upper()
        raw_date = item.get("date")
        if not title or not country or not isinstance(raw_date, str):
            continue
        try:
            when = datetime.fromisoformat(raw_date.strip())
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        events.append(
            {
                "title": title,
                "country": country,
                "date": when,
                "impact": impact,
                "forecast": str(item.get("forecast") or "").strip(),
                "previous": str(item.get("previous") or "").strip(),
                "actual": str(item.get("actual") or "").strip(),
            }
        )
    return events


# Last good copy of each weekly feed, and when a failed download may be
# retried. The feed allows only a few downloads per few minutes and many
# apps share one IP on a host like Streamlit Cloud, so the second (next
# week) download is the one most likely to be refused. A refused feed
# falls back to its last good copy instead of leaving next week blank,
# and is not hit again for FF_RETRY_SECONDS. Only used for live fetches
# (no injected getter), so tests stay independent.
FF_RETRY_SECONDS = 120
FF_STALE_SECONDS = 24 * 3600
_FF_STATE: dict[str, dict] = {}


def _read_ff_feed(url: str, getter=None) -> tuple[list[dict] | None, bool]:
    """(events, was_stale) for one weekly feed, or (None, False) if unreadable."""
    if getter is not None:
        try:
            return parse_ff_calendar(json.loads(getter(url))), False
        except Exception:
            return None, False
    import time

    state = _FF_STATE.setdefault(url, {})
    now = time.time()
    if now - state.get("failed_at", 0.0) >= FF_RETRY_SECONDS:
        for attempt in range(2):
            try:
                parsed = parse_ff_calendar(json.loads(fetch_text(url)))
            except Exception:
                if attempt == 0:
                    time.sleep(2)
                continue
            state.update({"events": parsed, "ok_at": now, "failed_at": 0.0})
            return parsed, False
        state["failed_at"] = now
    if state.get("events") is not None and now - state.get("ok_at", 0.0) <= FF_STALE_SECONDS:
        return state["events"], True
    return None, False


def fetch_red_folder_events(
    currencies: tuple[str, ...] | None = None,
    days_ahead: int = 7,
    getter=None,
    now: datetime | None = None,
) -> dict:
    """High-impact (red-folder) events in the next ``days_ahead`` days.

    Returns ``{"events", "available", "partial"}``: ``events`` sorted by
    date, each as in :func:`parse_ff_calendar`; ``available`` is False
    when neither calendar feed could be read; ``partial`` is True when
    only one of the two weekly feeds could be read, so the window may
    end before ``days_ahead``; ``stale`` is True when a feed that failed
    was replaced by its last good copy. ``currencies`` limits the result to those
    currency codes (``None`` keeps them all). Never raises: a failed
    feed is an honest empty/partial result, not fabricated events.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    end = moment + timedelta(days=days_ahead)
    # Start at London midnight, so today's releases that are already out stay on the list.
    start = moment.astimezone(ZoneInfo("Europe/London")).replace(hour=0, minute=0, second=0, microsecond=0)
    wanted = {
        code.strip().upper() for code in (currencies or ()) if code and code.strip()
    }
    events: list[dict] = []
    feeds_read = 0
    stale = False
    for url in FF_CALENDAR_URLS:
        parsed, was_stale = _read_ff_feed(url, getter)
        if parsed is None:
            continue
        feeds_read += 1
        stale = stale or was_stale
        events.extend(parsed)
    seen: set[tuple[str, str, str]] = set()
    upcoming: list[dict] = []
    for event in sorted(events, key=lambda item: item["date"]):
        if wanted and event["country"] not in wanted:
            continue
        if not start <= event["date"] <= end:
            continue
        key = (event["date"].isoformat(), event["country"], event["title"])
        if key in seen:
            continue
        seen.add(key)
        upcoming.append(event)
    return {
        "events": upcoming,
        "available": feeds_read > 0,
        "partial": 0 < feeds_read < len(FF_CALENDAR_URLS),
        "stale": stale,
    }


# --- Macro Desk trend helpers (spec section 4) ---------------------------
# Trend: Bullish if the latest close is above the 50-period EMA and the
# 50 EMA is rising; otherwise Bearish. Unavailable when there are not
# enough closes to form the EMA. These are pure functions, easy to change
# in one place if the user prefers market-structure trends instead.

def ema_series(values: list[float], period: int) -> list[float] | None:
    """Exponential moving average series, seeded with the SMA of the first ``period`` values."""
    if period <= 0 or len(values) < period:
        return None
    multiplier = 2 / (period + 1)
    seed = sum(values[:period]) / period
    series = [seed]
    for value in values[period:]:
        series.append((value - series[-1]) * multiplier + series[-1])
    return series


def trend_from_closes(closes: list[float], period: int = 50) -> str | None:
    """EMA trend for one close series: Bullish / Bearish / None (unavailable)."""
    finite = [float(c) for c in closes if isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(float(c))]
    if len(finite) < period + 1:
        return None
    series = ema_series(finite, period)
    if series is None or len(series) < 2:
        return None
    latest_ema, previous_ema = series[-1], series[-2]
    if finite[-1] > latest_ema and latest_ema > previous_ema:
        return "Bullish"
    return "Bearish"


def weekly_closes_from_daily(dates: list[str], closes: list[float]) -> list[float]:
    """Last close per ISO week, from daily closes with ISO date strings."""
    weekly: list[float] = []
    current_week: tuple[int, int] | None = None
    for day, close in zip(dates, closes):
        try:
            parsed = datetime.fromisoformat(str(day)).date()
        except ValueError:
            continue
        week = parsed.isocalendar()[:2]
        if week != current_week:
            current_week = week
            weekly.append(float(close))
        else:
            weekly[-1] = float(close)
    return weekly
