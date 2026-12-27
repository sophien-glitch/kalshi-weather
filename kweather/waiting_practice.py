"""Practice-only test of waiting orders: for each player prop pick, what if the order had been
placed a couple of cents under Kalshi's price and left to wait until the game started?

Once a pick's game has started, the app reads Kalshi's public trade history for that market
between the moment the pick was first shown and the start, and records whether the waiting
order would have filled. Two counts, because nobody can see where an order sits in line:
- "any trade": some trade printed at the order's price or better (an optimistic fill),
- "traded through": a trade at least 1c better than the order's price with the buyer on the
  other side, which would have reached the order wherever it sat in line (a sure fill).
Each filled order is graded like the pick, one share, at the order's price after the fee Kalshi
charges a posted order in that series (none for player props; see wait_fee).
Nothing here goes on Bet now or changes a pick; Dec 6 replay of Nov 25 to Dec 6 picks was
mixed (+2.7c a share by the first count, -0.6c by the second), so this checks it going forward.
"""
from datetime import datetime, timezone

from .fees import fee_per_contract

# Dec 26 (audit fix, her go-ahead): a waiting order is a posted order, and Kalshi charges posted
# orders only in series whose fee type includes a maker fee. Player props are "quadratic": no fee on
# a posted order. Each series' fee type is read from Kalshi and saved; until it is known the test
# keeps the buy-now fee, the cautious way.
FEES_SCHEMA = """CREATE TABLE IF NOT EXISTS series_fees (
  series TEXT PRIMARY KEY, fee_type TEXT, fee_multiplier REAL, fetched_at TEXT)"""
MAKER_RATE = 0.0175   # Kalshi's fee schedule for posted orders where a maker fee applies


def series_of(ticker):
    return str(ticker or "").split("-")[0]


def save_series_fees(db, kalshi, now_iso, limit=20):
    """Reads the fee type of series in the test that aren't saved yet. Returns how many were read."""
    db.x(FEES_SCHEMA)
    have = {r["series"] for r in db.q("SELECT series FROM series_fees")}
    want = sorted({series_of(r["ticker"]) for r in db.q("SELECT DISTINCT ticker FROM waiting_practice")} - have)
    got = 0
    for s in want[:limit]:
        try:
            d = kalshi.series(s) or {}
        except Exception:
            continue
        db.x("INSERT OR REPLACE INTO series_fees VALUES (?,?,?,?)",
             (s, d.get("fee_type"), d.get("fee_multiplier"), now_iso))
        got += 1
    return got


def wait_fee(price, fee_type, multiplier=None, rate=0.07):
    """The fee on one share of a posted (waiting) order: none where the series charges no maker fee,
    Kalshi's maker fee where it does, and the buy-now fee when the series' fee type isn't known."""
    import math
    if fee_type == "quadratic":
        return 0.0
    if fee_type == "quadratic_with_maker_fees":
        m = float(multiplier) if multiplier not in (None, "") else 1.0
        return math.ceil(round(MAKER_RATE * m * 10 * price * (1 - price) * 100, 6)) / 100 / 10
    return fee_per_contract(price, 10, rate)

SCHEMA = """CREATE TABLE IF NOT EXISTS waiting_practice (
  pick_id INTEGER PRIMARY KEY, ticker TEXT, side TEXT, price REAL, limit_price REAL,
  shown_at TEXT, start TEXT, trades INTEGER, filled_any INTEGER, filled_through INTEGER,
  checked_at TEXT
)"""


def _ts(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _side_price(trade, side):
    """The trade's price for our side, in dollars, or None."""
    for key in (f"{side}_price_dollars", f"{side}_price"):
        v = trade.get(key)
        if v not in (None, ""):
            v = float(v)
            return v / 100 if key.endswith("_price") and v > 1 else v
    other = "yes" if side == "no" else "no"
    for key in (f"{other}_price_dollars", f"{other}_price"):
        v = trade.get(key)
        if v not in (None, ""):
            v = float(v)
            v = v / 100 if key.endswith("_price") and v > 1 else v
            return round(1 - v, 4)
    return None


def would_fill(trades, side, limit):
    """(filled by any trade at the limit or better, filled by a trade through it) for a buy
    order on `side` at `limit` dollars."""
    any_fill = through = False
    for t in trades:
        p = _side_price(t, side)
        if p is None:
            continue
        if p <= limit + 1e-9:
            any_fill = True
        taker = str(t.get("taker_outcome_side") or t.get("taker_side") or "").lower()
        if p <= limit - 0.01 + 1e-9 and taker and taker != side:
            through = True
    return any_fill, through


def market_trades(kalshi, ticker, start_ts, end_ts, pages=5):
    out, cursor = [], None
    for _ in range(pages):
        params = {"ticker": ticker, "min_ts": int(start_ts), "max_ts": int(end_ts), "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        data = kalshi._get("/markets/trades", params)
        out.extend(data.get("trades") or [])
        cursor = data.get("cursor")
        if not cursor:
            break
    return out


def settings(cfg):
    return ((cfg.get("picks") or {}).get("waiting_practice")) or {}


def record_waiting(up):
    """Checks prop picks whose game has started. Returns how many were checked this run."""
    wc = settings(up.cfg)
    if not wc.get("enabled"):
        return 0
    up.db.x(SCHEMA)
    under = int(wc.get("under_cents", 2)) / 100
    since = str(wc.get("since") or "2026-12-07")
    now = up.now
    rows = up.db.q("""SELECT p.id, p.ticker, p.side, p.price, p.created_at, s.start
                      FROM picks p JOIN market_starts s ON s.ticker = p.ticker
                      LEFT JOIN waiting_practice w ON w.pick_id = p.id
                      WHERE p.category = 'props' AND w.pick_id IS NULL AND p.created_at >= ?
                      ORDER BY s.start""", (since,))
    checked = 0
    for r in rows:
        if checked >= int(wc.get("max_per_run", 60)):
            break
        try:
            start, shown = _ts(r["start"]), _ts(r["created_at"])
        except (TypeError, ValueError):
            continue
        if now < start:
            continue
        limit = round(r["price"] - under, 2)
        if start <= shown or limit <= 0:
            trades, fa, ft = [], False, False   # shown after the start: no time to wait
        else:
            trades = market_trades(up.kalshi, r["ticker"], shown.timestamp(), start.timestamp())
            fa, ft = would_fill(trades, r["side"], limit)
        up.db.x("INSERT OR REPLACE INTO waiting_practice VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (r["id"], r["ticker"], r["side"], r["price"], limit, r["created_at"], r["start"],
                 len(trades), int(fa), int(ft), up.now_iso))
        checked += 1
    try:
        save_series_fees(up.db, up.kalshi, up.now_iso)
    except Exception:
        pass
    return checked


from .closing import eastern_day  # noqa: E402


def waiting_stats(db, rate=0.07):
    """Finished picks in the test: what buying at the price did, and what the waiting order did
    under each fill count (an order that didn't fill neither wins nor loses)."""
    db.x(SCHEMA)
    db.x(FEES_SCHEMA)
    fees = {r["series"]: (r["fee_type"], r["fee_multiplier"]) for r in db.q("SELECT * FROM series_fees")}
    out = {"n": 0, "open": 0, "now_won": 0, "now_pnl": 0.0, "first": None, "last": None,
           "any": {"filled": 0, "won": 0, "pnl": 0.0, "now_pnl": 0.0},
           "through": {"filled": 0, "won": 0, "pnl": 0.0, "now_pnl": 0.0}}
    for r in db.q("""SELECT w.ticker, w.price, w.limit_price, w.filled_any, w.filled_through, w.start, p.result
                     FROM waiting_practice w JOIN picks p ON p.id = w.pick_id"""):
        if r["result"] not in ("won", "lost"):
            out["open"] += 1
            continue
        won = r["result"] == "won"
        now_cost = r["price"] + fee_per_contract(r["price"], 10, rate)
        now = (1 - now_cost) if won else -now_cost
        out["n"] += 1
        out["now_won"] += won
        out["now_pnl"] += now
        ft, mult = fees.get(series_of(r["ticker"]), (None, None))
        wait_cost = r["limit_price"] + wait_fee(r["limit_price"], ft, mult, rate)
        wait = (1 - wait_cost) if won else -wait_cost
        for key, hit in (("any", r["filled_any"]), ("through", r["filled_through"])):
            if hit:
                d = out[key]
                d["filled"] += 1
                d["won"] += won
                d["pnl"] += wait
                d["now_pnl"] += now
        day = eastern_day(r["start"])   # Dec 27 (her yes): the game's own day, not the UTC day
        out["first"] = day if not out["first"] or day < out["first"] else out["first"]
        out["last"] = day if not out["last"] or day > out["last"] else out["last"]
    return out
