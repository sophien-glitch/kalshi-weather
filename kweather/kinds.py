"""Sorts any Kalshi market into one of four kinds: weather, sports, combo or other.

- combo: a market that bundles several others (Kalshi calls these multivariate
  markets; their tickers start with KXMVE and they list their legs).
- weather: a series from config.yaml, or a temperature/rain/snow series.
- sports: the series' own category on Kalshi says Sports. If Kalshi can't be
  asked, a list of well-known sports ticker starts is used instead.
- other: everything else (economics, politics, culture, crypto...).

Series categories are looked up once and remembered in the database.
"""
import re

KINDS = ("weather", "sports", "combo", "other")


_TWIN = re.compile(r"^(KX[A-Z0-9]+?)PROT-")


def same_market(ticker):
    """The ticker the app's picks use for a market Kalshi also lists as a twin, like
    KXNBAPTSPROT-26DEC06...-10 for KXNBAPTS-26DEC06...-10 (same player, stat and line).
    Her bets on the twin count as bets on the pick. Anything else comes back unchanged."""
    return _TWIN.sub(r"\1-", str(ticker or ""))
KIND_NAMES = {"weather": "Weather", "sports": "Sports (single)", "combo": "Combos", "other": "Other"}

WEATHER_STARTS = ("KXHIGH", "KXLOW", "KXRAIN", "KXSNOW", "KXTEMP", "HIGH", "KXHURR", "KXTORNADO")
# Used only when Kalshi's own category can't be read.
SPORTS_STARTS = ("KXNFL", "KXNBA", "KXWNBA", "KXNHL", "KXMLB", "KXNCAA", "KXCFB", "KXCBB", "KXMLS",
                 "KXEPL", "KXUCL", "KXUEL", "KXLALIGA", "KXSERIEA", "KXBUNDESLIGA", "KXLIGUE1",
                 "KXUFC", "KXBOXING", "KXPGA", "KXLPGA", "KXATP", "KXWTA", "KXF1", "KXNASCAR",
                 "KXMARMAD", "KXHEISMAN", "KXSB", "KXWC", "KXSOCCER", "KXTENNIS", "KXGOLF", "KXCRICKET")
COMBO_START = "KXMVE"


def series_of(ticker):
    return (ticker or "").upper().split("-")[0]


def is_combo_ticker(ticker):
    return series_of(ticker).startswith(COMBO_START)


class Kinds:
    def __init__(self, db, kalshi=None, cities=None):
        self.db, self.kalshi = db, kalshi
        self.weather_series = {c["series"].upper() for c in (cities or [])}
        self.asked = set()
        self.unreachable = False

    def category(self, series):
        row = self.db.q("SELECT category FROM series_info WHERE series=?", (series,))
        if row:
            return row[0]["category"]
        if self.kalshi is None or self.unreachable or series in self.asked:
            return None
        self.asked.add(series)
        try:
            s = self.kalshi.series(series)
        except Exception as e:
            if getattr(e, "status", None) != 404:
                self.unreachable = True
            return None
        cats = [s.get("category") or ""] + list(s.get("categories") or [])
        cat = next((c for c in cats if c), "")
        self.db.x("INSERT OR REPLACE INTO series_info (series, category, title) VALUES (?,?,?)",
                  (series, cat, s.get("title") or ""))
        self.db.commit()
        return cat

    def kind(self, ticker, market=None):
        s = series_of(ticker)
        if is_combo_ticker(ticker) or (market and (market.get("legs") or market.get("mve_collection"))):
            return "combo"
        if s in self.weather_series or s.startswith(WEATHER_STARTS):
            return "weather"
        cat = (self.category(s) or "").lower()
        if cat:
            if "sport" in cat:
                return "sports"
            if re.search(r"climate|weather", cat):
                return "weather"
            return "other"
        return "sports" if s.startswith(SPORTS_STARTS) else "other"
