"""Practice only (Dec 11): Polymarket's price next to the app's NBA prop picks.

Polymarket lists many of the same NBA player props as Kalshi ("Payton Pritchard: Points
O/U 14.5" is Kalshi's "15+ points"), and its prices are free to read with no account. Each
run reads Polymarket's prop prices for games that haven't started, and the first time an NBA
prop pick can be matched to the same player, stat and line, it notes Polymarket's price for
the pick's side next to Kalshi's. The Record tab then shows whether picks Polymarket priced
higher than Kalshi win more than the rest.

Many Polymarket props barely trade, so a price counts only when someone is both buying and
selling within `max_spread_cents`. Nothing here changes Bet now or places anything: it is a
two-week test of one question, whether Polymarket's price is worth using as a filter.

Most Polymarket props had no buyers when picks first showed up (Dec 12: a usable price for 1
of 69), so from Dec 12 each open pick is also checked again in every run in the last
`late_minutes` before tip-off. The last of those checks is kept, and the Record tab splits
results by it too.
"""
from datetime import datetime
import re
from datetime import date, timedelta

from .kinds import same_market
from .sources.sgo import norm_name

BASE = "https://gamma-api.polymarket.com"
NBA_SERIES = {"KXNBAPTS": "points", "KXNBAREB": "rebounds", "KXNBAAST": "assists", "KXNBA3PT": "threes"}
STATS = set(NBA_SERIES.values())
_MONTHS = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
_TICKER_DAY = re.compile(r"-(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d{2})")
_SLUG_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})")
# 'Marcus Hale (New York) 25+ points, Atlanta at New York, Thu 7:20 PM ET' -> 'Marcus Hale'
_LABEL_PLAYER = re.compile(r"^(.*?)(?:\s*\([^)]*\))?\s+\d+\+\s")

LINES_SCHEMA = """CREATE TABLE IF NOT EXISTS poly_props (
  fetched_at TEXT, game_day TEXT, player TEXT, stat TEXT, line REAL,
  bid REAL, ask REAL, last REAL, volume REAL, slug TEXT)"""
CHECK_SCHEMA = """CREATE TABLE IF NOT EXISTS poly_check (
  ticker TEXT, side TEXT, checked_at TEXT, kalshi_price REAL, poly_bid REAL, poly_ask REAL,
  poly_price REAL, verdict TEXT, PRIMARY KEY (ticker, side))"""
LATE_COLUMNS = (("late_at", "TEXT"), ("late_bid", "REAL"), ("late_ask", "REAL"), ("late_price", "REAL"),
                ("late_verdict", "TEXT"))


def _check_table(db):
    """poly_check, with the near-tip-off columns added to a table made before Dec 12."""
    db.x(CHECK_SCHEMA)
    have = {r[1] for r in db.q("PRAGMA table_info(poly_check)")}
    for name, kind in LATE_COLUMNS:
        if name not in have:
            db.x(f"ALTER TABLE poly_check ADD COLUMN {name} {kind}")


def settings(cfg):
    return ((cfg.get("props") or {}).get("polymarket")) or {}


def enabled(cfg, today=None):
    """On, and (when `today` is given) not past the test's last day."""
    st = settings(cfg)
    if not st.get("enabled"):
        return False
    return today is None or not st.get("until") or today <= str(st["until"])


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def parse_market(m, slug=""):
    """One Polymarket prop market as a row, or None if it isn't an NBA points, rebounds,
    assists or threes over/under. 'Brandon Miller: Points O/U 22.5' -> brandon miller, points, 22.5."""
    stat = (m.get("sportsMarketType") or "").lower()
    line = _num(m.get("line"))
    q = m.get("question") or m.get("groupItemTitle") or ""
    if stat not in STATS or line is None or ":" not in q:
        return None
    day = _SLUG_DAY.search(slug or m.get("slug") or "")
    return {"player": norm_name(q.split(":")[0]), "stat": stat, "line": line,
            "game_day": day.group(1) if day else None, "bid": _num(m.get("bestBid")),
            "ask": _num(m.get("bestAsk")), "last": _num(m.get("lastTradePrice")),
            "volume": _num(m.get("volumeNum")), "slug": m.get("slug") or "",
            "starts": m.get("gameStartTime") or m.get("endDate")}


def fetch(http, now, series_id="10345", hours=36):
    """Prop rows for NBA games starting between now and `hours` from now. Polymarket's
    event end date is the game's start time."""
    params = {"series_id": series_id, "closed": "false", "limit": 100,
              "end_date_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end_date_max": (now + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    events = http.get_json(BASE + "/events", params=params) or []
    rows = []
    for e in events:
        for m in e.get("markets") or []:
            if m.get("closed"):
                continue
            r = parse_market(m, e.get("slug") or "")
            if r:
                r["starts"] = r.get("starts") or e.get("endDate") or e.get("startTime")
                rows.append(r)
    return rows


def price_for(row, side, max_spread):
    """Polymarket's price for the pick's side (Yes = over the line, No = under), the middle
    of its best buy and sell, or None when the market isn't really trading."""
    bid, ask = row.get("bid"), row.get("ask")
    if bid is None or ask is None or not 0 < bid < ask < 1 or ask - bid > max_spread:
        return None
    mid = (bid + ask) / 2
    return mid if side == "yes" else 1 - mid


def pick_key(ticker, label):
    """(player, stat, Polymarket line, game day) for an NBA prop pick, or None.
    KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15 with 'Payton Pritchard (Boston) 15+ points, ...'
    -> ('payton pritchard', 'points', 14.5, '2026-12-11')."""
    t = same_market(ticker)
    parts = t.split("-")
    stat = NBA_SERIES.get(parts[0])
    m = _TICKER_DAY.search(t)
    who = _LABEL_PLAYER.match(label or "")
    if not stat or not m or not who:
        return None
    try:
        floor = float(parts[-1])
        day = date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3))).isoformat()
    except (ValueError, KeyError):
        return None
    return norm_name(who.group(1)), stat, floor - 0.5, day


def verdict(poly, kalshi):
    if poly is None:
        return "thin"
    return "higher" if poly > kalshi else "lower"


def save_rows(db, now_iso, rows):
    db.x(LINES_SCHEMA)
    db.x("DELETE FROM poly_props WHERE fetched_at < ?", (now_iso[:10],))
    for r in rows:
        db.x("INSERT INTO poly_props VALUES (?,?,?,?,?,?,?,?,?,?)",
             (now_iso, r["game_day"], r["player"], r["stat"], r["line"], r["bid"], r["ask"],
              r["last"], r["volume"], r["slug"]))


def _minutes_to_start(starts, now_iso):
    try:
        a = datetime.fromisoformat(str(starts).replace("Z", "+00:00").replace(" ", "T"))
        b = datetime.fromisoformat(str(now_iso).replace("Z", "+00:00"))
        if a.tzinfo is None or b.tzinfo is None:
            return None
        return (a - b).total_seconds() / 60
    except (TypeError, ValueError):
        return None


def check_picks(db, cfg, now_iso, rows):
    """Notes Polymarket's price the first time each open NBA prop pick since the test began
    can be matched, and again in every run in the last `late_minutes` before its game starts
    (each later check replaces the one before). Returns how many first checks were noted."""
    _check_table(db)
    st = settings(cfg)
    since = str(st.get("since") or "2026-12-11")
    spread = float(st.get("max_spread_cents", 10)) / 100
    by = {(r["player"], r["stat"], r["line"], r["game_day"]): r for r in rows}
    n = 0
    for p in db.q("""SELECT p.ticker, p.side, p.price, p.label FROM picks p
                     LEFT JOIN poly_check c ON c.ticker=p.ticker AND c.side=p.side
                     WHERE p.category='props' AND p.result IS NULL AND c.ticker IS NULL
                       AND p.created_at >= ?""", (since,)):
        key = pick_key(p["ticker"], p["label"])
        row = by.get(key) if key else None
        if not row:
            continue
        poly = price_for(row, p["side"], spread)
        db.x("""INSERT OR IGNORE INTO poly_check (ticker, side, checked_at, kalshi_price, poly_bid,
                poly_ask, poly_price, verdict) VALUES (?,?,?,?,?,?,?,?)""",
             (p["ticker"], p["side"], now_iso, p["price"], row["bid"], row["ask"], poly,
              verdict(poly, p["price"] or 0)))
        n += 1
    late = float(st.get("late_minutes", 120))
    for p in db.q("""SELECT p.ticker, p.side, p.price, p.label FROM picks p
                     JOIN poly_check c ON c.ticker=p.ticker AND c.side=p.side
                     WHERE p.category='props' AND p.result IS NULL AND p.created_at >= ?""", (since,)):
        key = pick_key(p["ticker"], p["label"])
        row = by.get(key) if key else None
        mins = _minutes_to_start(row.get("starts"), now_iso) if row else None
        if mins is None or not 0 <= mins <= late:
            continue
        poly = price_for(row, p["side"], spread)
        db.x("""UPDATE poly_check SET late_at=?, late_bid=?, late_ask=?, late_price=?, late_verdict=?
                WHERE ticker=? AND side=?""",
             (now_iso, row["bid"], row["ask"], poly, verdict(poly, p["price"] or 0), p["ticker"], p["side"]))
    return n


def run(up):
    """One run's Polymarket step: read prices, note them on new prop picks. Never raises:
    a failure here only shows in the run's counts."""
    if not enabled(up.cfg, up.now_iso[:10]):
        return {}
    try:
        rows = fetch(up.http, up.now, str(settings(up.cfg).get("series_id") or "10345"))
        save_rows(up.db, up.now_iso, rows)
        out = {"markets": len(rows), "checked": check_picks(up.db, up.cfg, up.now_iso, rows)}
        out["near_tipoff"] = up.db.q("SELECT COUNT(*) AS n FROM poly_check WHERE late_at=?",
                                     (up.now_iso,))[0]["n"]
        return out
    except Exception as e:
        return {"error": str(e)[:120]}


def stats(db, cfg, late=False):
    """Finished NBA prop picks since the test began, by what Polymarket said: higher than
    Kalshi's price, same or lower, too thin to price, or not listed. Money is the picks'
    own practice result after fees. With `late`, by the last check before tip-off instead
    ("none" is then picks that weren't checked near tip-off)."""
    _check_table(db)
    col = "c.late_verdict" if late else "c.verdict"
    since = str(settings(cfg).get("since") or "2026-12-11")
    out = {k: {"n": 0, "won": 0, "pnl": 0.0, "open": 0} for k in ("higher", "lower", "thin", "none")}
    for r in db.q(f"""SELECT p.ticker, p.result, p.pnl_dollars, p.stake, {col} AS verdict FROM picks p
                     LEFT JOIN poly_check c ON c.ticker=p.ticker AND c.side=p.side
                     WHERE p.category='props' AND p.created_at >= ?""", (since,)):
        if not NBA_SERIES.get(same_market(r["ticker"]).split("-")[0]):
            continue
        d = out[r["verdict"] or "none"]
        if r["result"] in ("won", "lost"):
            d["n"] += 1
            d["won"] += r["result"] == "won"
            d["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)  # Dec 16: 1 share, like the rest of Record
        elif not r["result"]:
            d["open"] += 1
    for d in out.values():
        d["pnl"] = round(d["pnl"], 2)
    return out


def page_prices(db):
    """{(ticker, side): (Polymarket's price or None, verdict, near tip-off)} for the pick cards:
    the check near tip-off when there is one, else the first."""
    try:
        _check_table(db)
        return {(r["ticker"], r["side"]): (r["late_price"], r["late_verdict"], True) if r["late_verdict"]
                else (r["poly_price"], r["verdict"], False)
                for r in db.q("SELECT * FROM poly_check")}
    except Exception:
        return {}
