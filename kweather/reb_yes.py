"""Practice only (Dec 18, her yes): NBA rebounds Yes picks priced 86 to 93c.

NBA rebounds are practice only. Her Dec 17 study of the app's own picks found rebounds Yes at
86 to 93c (the price when the pick first showed, before the fee) did better than rebounds Yes
at other prices: 148 picks since Dec 1, 138 won, about +3.5c a share at 1 share after fees.
That's a past slice, so this test counts that band fresh from the Dec 18 games on, using the
practice picks the app already logs. Each pick is graded at 1 share after Kalshi's fee. Nothing
goes on Bet now and nothing is ordered. Verdict Jan 8.
"""

SERIES = "KXNBAREB"
LO, HI = 0.86, 0.93          # 86c up to (not including) 93c, before the fee
SINCE = "2026-12-18"         # game day, Eastern
VERDICT = "Jan 8"
NAME = "NBA rebounds Yes at 86 to 93¢"


def settings(cfg):
    return ((cfg or {}).get("picks") or {}).get("reb_yes_band") or {}


def stats(db):
    """1 share each, after Kalshi's fee: finished, won, money, still waiting."""
    out = {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "logged": 0}
    rows = db.q("""SELECT result, pnl_dollars, stake FROM picks
                   WHERE category='props' AND side='yes' AND ticker LIKE ? AND price IS NOT NULL
                     AND price >= ? AND price < ? AND market_date >= ?""",
                (SERIES + "-%", LO - 1e-9, HI - 1e-9, SINCE))
    for r in rows:
        if r["result"] in ("won", "lost"):
            out["logged"] += 1
            out["n"] += 1
            out["won"] += r["result"] == "won"
            out["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)
        elif not r["result"]:
            out["logged"] += 1
            out["open"] += 1
    out["pnl"] = round(out["pnl"], 2)
    return out
