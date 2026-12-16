"""Long-shot No test (practice only, never a pick, never bet).

People who trade Kalshi's daily-high markets report that buying No on ranges
priced at 1-4c Yes, late in the afternoon the day before, wins about 99 times in
100 for roughly +1c a contract. Others found a single loss wiping out weeks of
those gains. This logs a pretend bet whenever one shows up and grades it from
Kalshi's own result, so the page can show which is true for these cities.
"""
from datetime import timedelta

from .settle import pick_pnl

SCHEMA = """CREATE TABLE IF NOT EXISTS longshot_trials (
  ticker TEXT PRIMARY KEY, city TEXT, market_date TEXT, label TEXT, logged_at TEXT,
  yes_bid REAL, price REAL, stake INTEGER, result TEXT, pnl_dollars REAL, settled_at TEXT
)"""


def setup(db):
    db.x(SCHEMA)


def log_longshots(up, city, markets, today):
    """Logs pretend No bets on tomorrow's 1-4c Yes ranges between 4 and 8 PM local.
    Returns how many were logged this run."""
    cfg = up.cfg.get("long_shot_no") or {}
    if not cfg.get("enabled"):
        return 0
    setup(up.db)
    local = up.now + timedelta(hours=city["utc_offset_standard"])
    start, end = (cfg.get("hours_local") or [16, 20])[:2]
    if not (int(start) <= local.hour < int(end)):
        return 0
    lo = float(cfg.get("min_yes_bid_cents", 1)) / 100
    hi = float(cfg.get("max_yes_bid_cents", 4)) / 100
    stake = int(cfg.get("stake", 10))
    tomorrow = today + timedelta(days=1)
    n = 0
    for m in markets:
        if m["market_date"] != tomorrow:
            continue
        yb, na = m.get("yes_bid"), m.get("no_ask")
        if yb is None or na is None or not (lo - 1e-9 <= yb <= hi + 1e-9) or na >= 1:
            continue
        before = up.db.conn.total_changes
        up.db.x("""INSERT OR IGNORE INTO longshot_trials
                         (ticker, city, market_date, label, logged_at, yes_bid, price, stake)
                         VALUES (?,?,?,?,?,?,?,?)""",
                      (m["ticker"], city["name"], m["market_date"].isoformat(), m["label"],
                       up.now_iso, yb, na, stake))
        n += up.db.conn.total_changes - before
    return n


def grade_longshots(db, cfg, now_iso):
    """Grades waiting pretend bets from Kalshi's results already saved by settle."""
    setup(db)
    rate = float(cfg["picks"].get("fee_rate", 0.07))
    n = 0
    for r in db.q("""SELECT t.ticker, t.price, t.stake, s.result FROM longshot_trials t
                     JOIN settlements s ON s.ticker=t.ticker WHERE t.result IS NULL"""):
        won, pnl = pick_pnl("no", r["price"], r["stake"], r["result"], rate)
        db.x("UPDATE longshot_trials SET result=?, pnl_dollars=?, settled_at=? WHERE ticker=?",
             ("won" if won else "lost", round(pnl, 2), now_iso, r["ticker"]))
        n += 1
    return n


def summary(db):
    """{'logged', 'done', 'won', 'pnl', 'worst', 'recent'} for the page, or None."""
    try:
        rows = db.q("SELECT * FROM longshot_trials ORDER BY logged_at DESC")
    except Exception:
        return None
    done = [r for r in rows if r["result"]]
    return {"logged": len(rows), "done": len(done),
            "won": sum(1 for r in done if r["result"] == "won"),
            # Dec 16 (text audit #21): money at 1 share, like the rest of Record.
            "pnl": sum((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in done),
            "worst": min(((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in done), default=0.0),
            "recent": rows[:5]}
