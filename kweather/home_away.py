"""NBA points No, home vs away (Dec 19, her yes).

Her Dec 19 question was whether home court matters for any bet. Across all player picks it made
no steady difference (home +$5.00 on 1,478 picks, away +$0.69 on 1,461, 1 share after fees), and
two kinds split in opposite directions: NBA points No did better with the player at home (+$4.19
on 136 against -$3.65 on 120), NFL yards No better away. That looks like chance, so nothing on
Bet now changes. This module only tracks the NBA points No split on its own Record row: every
logged pick since Nov 20, Bet now or practice, 1 share after Kalshi's fee, judged at 100 picks
on each side. Read-only: nothing is ordered.

Home or away is the player's team, read from the ticker: KXNBAPTS-26DEC19ATLNYK-NYKJBRUNSON11-10
is a New York player (the home team, listed second) in Atlanta at New York.
"""
SINCE = "2026-11-20"
NAME = "NBA points No, home vs away"
SERIES = "KXNBAPTS"


def where(ticker):
    """'home', 'away' or None for a player prop ticker."""
    from .look import game_codes
    away, home = game_codes(ticker)
    parts = str(ticker or "").split("-")
    if not away or len(parts) < 3:
        return None
    mine = parts[2]
    at_home, at_away = mine.startswith(home), mine.startswith(away)
    if at_home and not at_away:
        return "home"
    if at_away and not at_home:
        return "away"
    if at_home and at_away:   # one code starts the other: the longer match wins
        return "home" if len(home) >= len(away) else "away"
    return None


def stats(db):
    """{'home': {...}, 'away': {...}}, each: finished, won, expected wins, money at 1 share after
    the fee, still waiting."""
    out = {k: {"n": 0, "won": 0, "exp": 0.0, "pnl": 0.0, "open": 0} for k in ("home", "away")}
    rows = db.q("""SELECT ticker, prob, result, pnl_dollars, stake FROM picks WHERE category='props'
                   AND side='no' AND ticker LIKE ? AND market_date >= ?""", (SERIES + "-%", SINCE))
    for r in rows:
        w = where(r["ticker"])
        if not w:
            continue
        d = out[w]
        if r["result"] in ("won", "lost"):
            d["n"] += 1
            d["won"] += r["result"] == "won"
            d["exp"] += r["prob"] or 0
            d["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)
        elif not r["result"]:
            d["open"] += 1
    for d in out.values():
        d["pnl"], d["exp"] = round(d["pnl"], 2), round(d["exp"], 1)
    return out
