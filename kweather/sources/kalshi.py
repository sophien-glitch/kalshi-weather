"""Kalshi public market data, read-only.

This file only reads public prices and results, with no key. Your own bets
are read (optionally, view-only) in kalshi_account.py. There is deliberately
no code anywhere in this app that places, changes or cancels an order.
"""
import re
from datetime import date

from ..http import HttpError

MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
EVENT_DATE_RE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})$")


def event_date(event_ticker):
    """KXHIGHNY-26NOV20 -> date(2026, 11, 20). None if it doesn't parse."""
    m = EVENT_DATE_RE.search(event_ticker or "")
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return date(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))
    except ValueError:
        return None


def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _dollars(m, key):
    """Prices come as strings like "0.5600" in *_dollars fields. Older
    responses used whole cents in the bare field; accept either."""
    v = _num(m.get(key + "_dollars"))
    if v is not None:
        return v
    v = _num(m.get(key))
    return v / 100 if v is not None else None


def _count(m, key):
    """Contract counts come as strings like "120.00" in *_fp fields."""
    v = _num(m.get(key + "_fp"))
    return v if v is not None else _num(m.get(key))


def parse_market(m):
    return {
        "ticker": m.get("ticker"),
        "event_ticker": m.get("event_ticker"),
        "market_date": event_date(m.get("event_ticker")),
        "label": m.get("yes_sub_title") or m.get("subtitle") or m.get("title") or m.get("ticker"),
        "title": m.get("title") or None,
        "strike_type": m.get("strike_type"),
        "floor": _num(m.get("floor_strike")),
        "cap": _num(m.get("cap_strike")),
        "yes_bid": _dollars(m, "yes_bid"),
        "yes_ask": _dollars(m, "yes_ask"),
        "no_bid": _dollars(m, "no_bid"),
        "no_ask": _dollars(m, "no_ask"),
        "yes_bid_size": _count(m, "yes_bid_size"),
        "yes_ask_size": _count(m, "yes_ask_size"),
        "volume": _count(m, "volume"),
        "status": m.get("status"),
        "result": m.get("result") or None,
        "expiration_value": m.get("expiration_value") or None,
        "close_time": m.get("close_time"),
        "expected_expiration": m.get("expected_expiration_time") or m.get("close_time"),
        "rules_primary": m.get("rules_primary") or "",
        # Combos (Kalshi calls them multivariate markets) list the markets they bundle.
        "mve_collection": m.get("mve_collection_ticker") or None,
        "legs": [{"event_ticker": l.get("event_ticker"), "market_ticker": l.get("market_ticker"),
                  "side": (l.get("side") or "yes").lower()}
                 for l in (m.get("mve_selected_legs") or []) if l.get("market_ticker")],
    }


def depth_from_orderbook(ob):
    """Kalshi's book lists bids only. A No bid at 65c is a Yes ask at 35c, so
    the size behind the best No bid is what you could buy Yes at, and vice versa.
    Returns (yes_ask_size, no_ask_size)."""
    book = ob.get("orderbook_fp") or ob.get("orderbook") or {}

    def best_size(levels):
        best = None
        for lvl in levels or []:
            price, qty = _num(lvl[0]), _num(lvl[1])
            if price is None or qty is None:
                continue
            if price > 1:  # old format: whole cents
                price = price / 100
            if best is None or price > best[0]:
                best = (price, qty)
        return best[1] if best else None

    no_levels = book.get("no_dollars") or book.get("no")
    yes_levels = book.get("yes_dollars") or book.get("yes")
    return best_size(no_levels), best_size(yes_levels)


class KalshiClient:
    def __init__(self, http, base_urls):
        self.http = http
        self.base_urls = list(base_urls)
        self.working_base = None

    def _get(self, path, params=None):
        bases = [self.working_base] if self.working_base else self.base_urls
        last = None
        for base in bases:
            try:
                data = self.http.get_json(base.rstrip("/") + path, params=params)
                self.working_base = base
                return data
            except HttpError as e:
                last = e
                if e.status and e.status < 500 and e.status not in (403, 404, 429):
                    raise
        raise last

    def _paged_markets(self, params):
        out, cursor = [], None
        for _ in range(20):
            p = dict(params, limit=200)
            if cursor:
                p["cursor"] = cursor
            data = self._get("/markets", p)
            out.extend(data.get("markets") or [])
            cursor = data.get("cursor")
            if not cursor:
                break
        return out

    def open_markets(self, series_ticker):
        return self._paged_markets({"series_ticker": series_ticker, "status": "open"})

    def event_markets(self, event_ticker):
        """Every market in one day's event, whatever its status (for settling)."""
        return self._paged_markets({"event_ticker": event_ticker})

    def market(self, ticker):
        """One market by ticker, whatever its status (for grading your own bets)."""
        return self._get(f"/markets/{ticker}").get("market") or {}

    def historical_market(self, ticker):
        """One settled market from Kalshi's archive (GET /historical/markets/{ticker}, no key needed).
        Dec 26 (her "Yes to all"): older markets move there and drop out of /markets."""
        return self._get(f"/historical/markets/{ticker}").get("market") or {}

    def markets_by_ticker(self, tickers):
        """Current data for a list of markets (up to 100 per request)."""
        out = {}
        tickers = list(dict.fromkeys(tickers))
        for i in range(0, len(tickers), 100):
            chunk = tickers[i:i + 100]
            data = self._get("/markets", {"tickers": ",".join(chunk), "limit": 1000})
            for m in data.get("markets") or []:
                out[m.get("ticker")] = m
        return out

    def series(self, series_ticker):
        """One series' details (its category, like Sports or Climate)."""
        return self._get(f"/series/{series_ticker}").get("series") or {}

    def open_combos(self, limit=200, pages=1):
        """Open combo markets (Kalshi calls them multivariate), newest first.

        /events/multivariate only returns old, settled combos, so ask the
        markets list for open combos directly.
        """
        out, cursor = [], None
        for _ in range(pages):
            p = {"limit": limit, "status": "open", "mve_filter": "only"}
            if cursor:
                p["cursor"] = cursor
            data = self._get("/markets", p)
            out.extend(data.get("markets") or [])
            cursor = data.get("cursor")
            if not cursor:
                break
        return out

    def combo_events(self, limit=100, pages=2):
        """Recently made combo (multivariate) events, with their markets."""
        out, cursor = [], None
        for _ in range(pages):
            p = {"limit": limit, "with_nested_markets": "true"}
            if cursor:
                p["cursor"] = cursor
            data = self._get("/events/multivariate", p)
            out.extend(data.get("events") or [])
            cursor = data.get("cursor")
            if not cursor:
                break
        return out

    def orderbooks(self, tickers):
        books = {}
        tickers = list(tickers)
        for i in range(0, len(tickers), 100):
            data = self._get("/markets/orderbooks", {"tickers": tickers[i:i + 100]})
            for ob in data.get("orderbooks") or []:
                books[ob.get("ticker")] = ob
        return books
