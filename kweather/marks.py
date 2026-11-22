"""Where each practice pick that hasn't finished stands right now: what Kalshi
would pay for it this minute and when Kalshi expects to settle it. Read once a
run from Kalshi's public market data. A market that has already been decided is
recorded as settled so the pick is graded on this run, not the next morning."""
from .sources.kalshi import parse_market


def mark_open_picks(db, kalshi, now_iso):
    tickers = [r["ticker"] for r in db.q("SELECT DISTINCT ticker FROM picks WHERE result IS NULL")]
    if not tickers:
        return {"marked": 0, "decided": 0}
    raw = kalshi.markets_by_ticker(tickers)
    marked = decided = 0
    for t, m in raw.items():
        m = parse_market(m)
        db.x("""INSERT OR REPLACE INTO pick_marks (ticker, fetched_at, yes_bid, yes_ask, no_bid, no_ask,
                status, result, settles_at, volume) VALUES (?,?,?,?,?,?,?,?,?,?)""",
             (t, now_iso, m["yes_bid"], m["yes_ask"], m["no_bid"], m["no_ask"], m["status"],
              m["result"], m["expected_expiration"], m["volume"]))
        marked += 1
        if m["result"] in ("yes", "no"):
            db.x("INSERT OR REPLACE INTO settlements VALUES (?,?,?,?,?)",
                 (t, m["event_ticker"], m["result"], m["expiration_value"], now_iso))
            decided += 1
    db.commit()
    return {"marked": marked, "decided": decided}
