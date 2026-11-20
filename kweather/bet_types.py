"""Splits your graded bets by kind (weather, sports singles, combos, other) and
prints a short table in the run log. Read-only: it reads the graded bets the
app already stored and, for any market it can't sort from its ticker, Kalshi's
public series info (no key). It never places, changes or cancels anything.
"""
TYPES = ["weather", "sports", "combo", "other"]
LABELS = {"weather": "Weather", "sports": "Sports singles", "combo": "Combos / parlays",
          "other": "Other"}

# Kalshi's combo (multivariate) markets all start with KXMVE.
COMBO_PREFIXES = ("KXMVE",)
WEATHER_WORDS = ("HIGH", "LOWT", "RAIN", "SNOW", "TEMP", "HURR", "TORNADO", "WEATHER", "HEAT")
SPORTS_WORDS = ("NFL", "NBA", "MLB", "NHL", "NCAA", "CFB", "CBB", "WNBA", "MLS", "EPL", "UCL",
                "UEL", "LALIGA", "SERIEA", "BUNDESLIGA", "LIGUE1", "LIGAMX", "UFC", "PGA",
                "LPGA", "ATP", "WTA", "TENNIS", "F1", "NASCAR", "INDY", "BOXING", "GOLF",
                "SOCCER", "CRICKET", "IPL", "SB", "SUPERBOWL", "WORLDSERIES", "STANLEY",
                "MARCHMAD", "HEISMAN", "MVP", "FIFA", "WC", "OLYMPIC")


def series_of(ticker):
    return (ticker or "").upper().split("-")[0]


def guess_type(ticker):
    """Best guess from the ticker alone; None when it can't tell."""
    s = series_of(ticker)
    if s.startswith(COMBO_PREFIXES):
        return "combo"
    core = s[2:] if s.startswith("KX") else s
    if core.startswith(WEATHER_WORDS):
        return "weather"
    if core.startswith(SPORTS_WORDS):
        return "sports"
    return None


def type_from_category(category):
    c = (category or "").lower()
    if "weather" in c or "climate" in c:
        return "weather"
    if "sport" in c:
        return "sports"
    return "other" if c else None


class SeriesInfo:
    """Looks up each series' category on Kalshi once per run."""

    def __init__(self, kalshi):
        self.kalshi, self.cache, self.failed = kalshi, {}, 0

    def category(self, series):
        if series not in self.cache:
            try:
                data = self.kalshi._get(f"/series/{series}")
                self.cache[series] = ((data or {}).get("series") or {}).get("category")
            except Exception:
                self.cache[series] = None
                self.failed += 1
        return self.cache[series]


def bet_type(ticker, info=None):
    if series_of(ticker).startswith(COMBO_PREFIXES):
        return "combo"
    if info is not None:
        t = type_from_category(info.category(series_of(ticker)))
        if t:
            return t
    return guess_type(ticker) or "other"


def _blank():
    return {"n": 0, "won": 0, "lost": 0, "sold": 0, "up": 0, "staked": 0.0, "fees": 0.0, "pnl": 0.0}


def _add(t, r):
    t["n"] += 1
    t[r["status"]] += 1
    t["up"] += 1 if (r["pnl"] or 0) > 0 else 0
    t["staked"] += (r["price"] or 0) * (r["contracts"] or 0)
    t["fees"] += r["fees"] or 0
    t["pnl"] += r["pnl"] or 0


def breakdown(db, kalshi=None):
    """Totals per kind of bet, plus per series inside each kind, over settled bets."""
    info = SeriesInfo(kalshi) if kalshi is not None else None
    rows = db.q("SELECT ticker, status, price, contracts, fees, pnl FROM bet_results "
                "WHERE status IN ('won', 'lost', 'sold')")
    kinds = {k: _blank() for k in TYPES}
    series = {}
    for r in rows:
        k = bet_type(r["ticker"], info)
        _add(kinds[k], r)
        _add(series.setdefault(f"{k}|{series_of(r['ticker'])}", _blank()), r)
    for t in list(kinds.values()) + list(series.values()):
        for f in ("staked", "fees", "pnl"):
            t[f] = round(t[f], 2)
    return {"kinds": kinds, "series": series, "lookups_failed": info.failed if info else 0}


def _line(label, t):
    held = t["won"] + t["lost"]
    win = f"{t['won'] / held:.0%}" if held else "n/a"
    return (f"{label}: {t['n']} bets, ${t['staked']:.2f} staked, ${t['fees']:.2f} fees, "
            f"{t['pnl']:+.2f} dollars after fees, won {t['won']} of {held} held to the end ({win}), "
            f"{t['sold']} sold early, {t['up']} made money")


def print_breakdown(b, top=12):
    print("Your bets by kind (settled, after fees):")
    for k in TYPES:
        t = b["kinds"][k]
        if t["n"]:
            print("  " + _line(LABELS[k], t))
    print(f"  Biggest series (top {top} by number of bets):")
    biggest = sorted(b["series"].items(), key=lambda kv: -kv[1]["n"])[:top]
    for key, t in biggest:
        k, s = key.split("|", 1)
        print("    " + _line(f"{s} [{LABELS[k]}]", t))
    if b.get("lookups_failed"):
        print(f"  note: {b['lookups_failed']} series lookup(s) failed; those were sorted by ticker.")
