"""Kalshi combos at their real price (Dec 25, her "sure" to the drawing). Every Kalshi combo the
app priced is scored as if bought: 1 share at Kalshi's Yes price when the app first checked it,
after the fee. Nothing is bet and Bet now doesn't change.

The question is whether combos win as often as the app's chance says (its legs' chances
multiplied). If they do, the combos Kalshi prices at or below that chance (the ones the app
would pick, about 1 every 2 days) should make money. Those alone would take until about July to
reach 100 results, so the verdict pools every combo.

Combos that share a game are linked, so each game counts once a day: a combo is left out when
one of its games is already in an earlier combo that day (in the order the app first checked
them). Same-game combos are left out too, since the app's chance treats their legs as unlinked.
"""
from datetime import datetime, timedelta, timezone

from .closing import _eastern_date
from .fees import fee_per_contract
from .sources.kalshi import parse_market

NAME = "Kalshi combos at their real price"
START = "2026-11-21"
VERDICT = "Jan 8"
LOOKUPS = 300          # combos looked up a run (100 a request)
DIRECT_MAX = 30         # ones the list missed, looked up one by one
WAIT_HOURS = 6         # look a combo up only this long after it was first checked

SCHEMA = """CREATE TABLE IF NOT EXISTS combo_test (
  ticker TEXT PRIMARY KEY, first_at TEXT, day TEXT, ask REAL, chance REAL, games TEXT,
  result TEXT, looked_at TEXT, pnl REAL)"""


def collect(db):
    """Adds every combo first checked with a Kalshi price and a chance, not same-game. Returns new rows."""
    db.x(SCHEMA)
    rows = db.q("""SELECT c.ticker, c.checked_at, c.yes_ask, c.legs_prob FROM combo_checks c
                   JOIN (SELECT ticker, MIN(checked_at) t FROM combo_checks GROUP BY ticker) f
                     ON f.ticker = c.ticker AND f.t = c.checked_at
                   LEFT JOIN combo_test x ON x.ticker = c.ticker
                   WHERE x.ticker IS NULL AND c.same_game = 0 AND c.legs_prob > 0
                     AND c.yes_ask > 0 AND c.yes_ask < 1""")
    for r in rows:
        db.x("INSERT OR IGNORE INTO combo_test (ticker, first_at, day, ask, chance) VALUES (?,?,?,?,?)",
             (r["ticker"], r["checked_at"], str(_eastern_date(r["checked_at"])), r["yes_ask"], r["legs_prob"]))
    return len(rows)


def settle(db, kalshi, now_utc, rate=0.07):
    """Looks up open combos on Kalshi and saves each one's games and result. Returns how many settled."""
    db.x(SCHEMA)
    cut = (now_utc - timedelta(hours=WAIT_HOURS)).isoformat(timespec="seconds")
    now_iso = now_utc.isoformat(timespec="seconds")
    open_ = db.q("""SELECT ticker, ask FROM combo_test WHERE result IS NULL AND first_at < ?
                    ORDER BY looked_at IS NOT NULL, looked_at, first_at LIMIT ?""", (cut, LOOKUPS))
    if not open_:
        return 0
    ask = {r["ticker"]: r["ask"] for r in open_}
    got = kalshi.markets_by_ticker(list(ask))
    for t in [t for t in ask if t not in got][:DIRECT_MAX]:
        try:
            raw = kalshi.market(t)
        except Exception:
            continue
        if raw:
            got[t] = raw
    done = 0
    for t in ask:
        raw = got.get(t)
        if not raw:
            db.x("UPDATE combo_test SET looked_at=? WHERE ticker=?", (now_iso, t))
            continue
        m = parse_market(raw)
        games = ",".join(sorted({l["event_ticker"] for l in m["legs"] if l.get("event_ticker")}))
        res, pnl = None, None
        if m["result"] in ("yes", "no"):
            fee = fee_per_contract(ask[t], 1, rate)
            res = "won" if m["result"] == "yes" else "lost"
            pnl = round((1 - ask[t] - fee) if res == "won" else -(ask[t] + fee), 4)
        elif m["result"] == "scalar" and (m["status"] or "") in ("finalized", "settled"):
            res = "void"
        db.x("UPDATE combo_test SET games=COALESCE(NULLIF(?, ''), games), result=?, pnl=?, looked_at=? WHERE ticker=?",
             (games, res, pnl, now_iso, t))
        done += res is not None
    return done


def stats(db):
    """{"low"/"high": {"priced", "n", "won", "exp", "pnl"}, "all": {...}, "first"}: "low" is
    Kalshi's price at or below the app's chance. Finished combos count once per game a day."""
    db.x(SCHEMA)
    out = {k: {"priced": 0, "n": 0, "won": 0, "exp": 0.0, "pnl": 0.0} for k in ("low", "high", "all")}
    used, first = {}, None
    for r in db.q("SELECT * FROM combo_test ORDER BY first_at, ticker"):
        grp = "low" if r["ask"] <= r["chance"] + 1e-9 else "high"
        out[grp]["priced"] += 1
        out["all"]["priced"] += 1
        first = first or r["day"]
        if r["result"] not in ("won", "lost"):
            continue
        games = set(filter(None, (r["games"] or "").split(",")))
        day = used.setdefault(r["day"], set())
        if not games or games & day:
            continue
        day |= games
        for k in (grp, "all"):
            x = out[k]
            x["n"] += 1
            x["won"] += r["result"] == "won"
            x["exp"] += float(r["chance"])
            x["pnl"] += float(r["pnl"] or 0)
    out["first"] = first
    return out
