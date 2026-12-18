"""Practice only (Dec 18, her yes): NBA threes Yes picks on the 1+ line only.

NBA threes Yes is practice only. Her Dec 17 study of the app's own picks found its losses came
from lines of 2 or more threes (18 of 34 won when the app expected about 75%, -$5.91 after
fees), while the 1+ line did well (232 of 266 won, +$7.35 after fees). That's a past slice, so
this test counts threes Yes picks on the 1+ line fresh from the Dec 18 games on, using the
practice picks the app already logs, at any price. Each is graded at 1 share after Kalshi's fee.
Nothing goes on Bet now and nothing is ordered. Verdict Jan 8.
"""
import re

SERIES = "KXNBA3PT"
SINCE = "2026-12-18"         # game day, Eastern
VERDICT = "Jan 8"
NAME = "NBA threes Yes on the 1+ line"
LINE = re.compile(r"(\d+)\+")


def settings(cfg):
    return ((cfg or {}).get("picks") or {}).get("threes_one") or {}


def line_of(label):
    """1 for '... 1+ threes', or None when the label names no line."""
    m = LINE.search(label or "")
    return int(m.group(1)) if m else None


def stats(db):
    """1 share each, after Kalshi's fee: finished, won, money, still waiting."""
    out = {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "logged": 0}
    rows = db.q("""SELECT label, result, pnl_dollars, stake FROM picks
                   WHERE category='props' AND side='yes' AND ticker LIKE ? AND market_date >= ?""",
                (SERIES + "-%", SINCE))
    for r in rows:
        if line_of(r["label"]) != 1:
            continue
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
