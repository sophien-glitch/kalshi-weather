"""Practice-only test of hourly temperature markets: what would a bot have made buying the
favorite in each band a set time before the hour?

Kalshi runs hourly temperature markets (Miami, NYC, Chicago, LA): one event an hour, about ten
bands, each settling on the reading at the hour. Updates here run about once an hour and take
a while, so the app can't act minutes before each hour. Instead, once a market has settled,
the app reads Kalshi's public trade history and takes the last trade at or before
`minutes_before` the hour. The "favorite" is the side that price favored (Yes at 50c or more,
otherwise No), bought `over_cents` above the last trade as a stand-in for paying the ask,
1 share, graded after Kalshi's fee. Results are grouped by the Yes price at that moment.

Nothing here places an order, goes on Bet now or changes a pick: the app stays read-only.
Dec 7 check of 1,800 markets over 5 days: buying the favorite 30 minutes before the hour
made about 3 to 4c a share when Yes was 5 to 35c and lost about 13c when Yes was 65 to 85c.
This checks whether that holds going forward.
"""
from datetime import datetime, timezone

from .fees import fee_per_contract
from .waiting_practice import _side_price, market_trades

SCHEMA = """CREATE TABLE IF NOT EXISTS hourly_practice (
  ticker TEXT PRIMARY KEY, series TEXT, event TEXT, close_time TEXT, yes_price REAL,
  trades INTEGER, result TEXT, checked_at TEXT
)"""

BANDS = [(0.0, 0.05), (0.05, 0.15), (0.15, 0.35), (0.35, 0.65), (0.65, 0.85), (0.85, 0.95), (0.95, 1.01)]


def settings(cfg):
    return ((cfg.get("picks") or {}).get("hourly_practice")) or {}


def _ts(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def price_before(trades, cutoff_ts):
    """The Yes price of the last trade at or before cutoff_ts (seconds), or None."""
    best = None
    for t in trades:
        when = t.get("created_time")
        p = _side_price(t, "yes")
        if not when or p is None:
            continue
        try:
            ts = _ts(when).timestamp()
        except (TypeError, ValueError):
            continue
        if ts <= cutoff_ts and (best is None or ts >= best[0]):
            best = (ts, p)
    return None if best is None else best[1]


def favorite_result(yes_price, result, over_cents=1, rate=0.07, contracts=10):
    """(side, won, dollars a share) for buying the favored side over_cents above yes_price."""
    side = "yes" if yes_price >= 0.5 else "no"
    p = yes_price if side == "yes" else 1 - yes_price
    cost = min(0.99, round(p + over_cents / 100, 2))
    fee = fee_per_contract(cost, contracts, rate)
    won = result == side
    return side, won, ((1 - cost - fee) if won else (-cost - fee))


def band_of(yes_price):
    for lo, hi in BANDS:
        if lo <= yes_price < hi:
            return lo, hi
    return BANDS[-1]


def record_hourly(up):
    """Logs settled hourly markets since `since`. Returns how many were checked this run."""
    hc = settings(up.cfg)
    if not hc.get("enabled"):
        return 0
    up.db.x(SCHEMA)
    since = _ts(hc.get("since") or "2026-12-07T13:00:00Z")
    before = int(hc.get("minutes_before", 30)) * 60
    cap = int(hc.get("max_per_run", 300))
    have = {r["ticker"] for r in up.db.q("SELECT ticker FROM hourly_practice")}
    checked = 0
    for series in hc.get("series") or ():
        if checked >= cap:
            break
        try:
            ms = up.kalshi._paged_markets({"series_ticker": series, "status": "settled",
                                           "min_close_ts": int(since.timestamp())})
        except Exception:
            continue
        ms = sorted((m for m in ms if m.get("result") in ("yes", "no") and m.get("ticker") not in have),
                    key=lambda m: str(m.get("close_time") or ""))
        for m in ms:
            if checked >= cap:
                break
            try:
                close = _ts(m.get("close_time"))
            except (TypeError, ValueError):
                continue
            if close < since:
                continue
            cut = close.timestamp() - before
            trades = market_trades(up.kalshi, m["ticker"], cut - 3 * 3600, cut, pages=1)
            yp = price_before(trades, cut)
            up.db.x("INSERT OR REPLACE INTO hourly_practice VALUES (?,?,?,?,?,?,?,?)",
                    (m["ticker"], series, m.get("event_ticker"), close.isoformat(), yp, len(trades),
                     m["result"], up.now_iso))
            checked += 1
    return checked


def hourly_stats(db, cfg):
    """Finished markets that had a trade before the cutoff, grouped by the Yes price then."""
    hc = settings(cfg)
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    over = int(hc.get("over_cents", 1))
    db.x(SCHEMA)
    out = {"n": 0, "untraded": 0, "won": 0, "pnl": 0.0, "first": None, "last": None, "bands": {}}
    for r in db.q("SELECT yes_price, result, close_time FROM hourly_practice"):
        if r["yes_price"] is None:
            out["untraded"] += 1
            continue
        _, won, pnl = favorite_result(r["yes_price"], r["result"], over, rate)
        lo, hi = band_of(r["yes_price"])
        b = out["bands"].setdefault((lo, hi), {"n": 0, "won": 0, "pnl": 0.0})
        for d in (out, b):
            d["n"] += 1
            d["won"] += won
            d["pnl"] += pnl
        day = str(r["close_time"])[:10]
        out["first"] = day if not out["first"] or day < out["first"] else out["first"]
        out["last"] = day if not out["last"] or day > out["last"] else out["last"]
    return out
