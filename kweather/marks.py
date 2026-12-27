"""Where each practice pick that hasn't finished stands right now: what Kalshi
would pay for it this minute and when Kalshi expects to settle it. Read once a
run from Kalshi's public market data. A market that has already been decided is
recorded as settled so the pick is graded on this run, not the next morning."""
import re

from .sources.kalshi import parse_market

# Dec 27 (audit fix 2): Kalshi lists each player bet twice. The twin (KXNBAPTSPROT-...) is the
# injury-protected version; its price can differ from the pick's by a few cents either way.
TWIN_SERIES = ("KXNBAPTS", "KXNBAREB", "KXNBAAST", "KXNBA3PT",
               "KXNFLPASSYDS", "KXNFLRSHYDS", "KXNFLRECYDS", "KXNFLREC")


def twin_of(ticker):
    """KXNBAPTS-26DEC27...-25 -> KXNBAPTSPROT-26DEC27...-25; None for anything else."""
    head, _, rest = str(ticker or "").partition("-")
    return f"{head}PROT-{rest}" if head in TWIN_SERIES and rest else None


def mark_open_picks(db, kalshi, now_iso):
    tickers = [r["ticker"] for r in db.q("SELECT DISTINCT ticker FROM picks WHERE result IS NULL")]
    if not tickers:
        return {"marked": 0, "decided": 0}
    twins = {t: twin_of(t) for t in tickers if twin_of(t)}
    raw = kalshi.markets_by_ticker(tickers + list(twins.values()))
    marked = decided = 0
    for t in tickers:
        if t not in raw:
            continue
        m = parse_market(raw[t])
        tw = raw.get(twins.get(t))
        tw = parse_market(tw) if tw else None
        tw_ok = tw and (tw["status"] or "") in ("active", "open")
        db.x("""INSERT OR REPLACE INTO pick_marks (ticker, fetched_at, yes_bid, yes_ask, no_bid, no_ask,
                status, result, settles_at, volume, twin_ticker, twin_yes_ask) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
             (t, now_iso, m["yes_bid"], m["yes_ask"], m["no_bid"], m["no_ask"], m["status"],
              m["result"], m["expected_expiration"], m["volume"],
              tw["ticker"] if tw_ok else None, tw["yes_ask"] if tw_ok else None))
        marked += 1
        if m["result"] in ("yes", "no"):
            db.x("INSERT OR REPLACE INTO settlements VALUES (?,?,?,?,?)",
                 (t, m["event_ticker"], m["result"], m["expiration_value"], now_iso))
            decided += 1
    db.commit()
    return {"marked": marked, "decided": decided}
