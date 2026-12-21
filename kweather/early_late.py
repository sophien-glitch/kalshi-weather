"""Player picks shown early vs late (Dec 21, her "drop the wait" and "Build Record").

Until Dec 21 a player pick first shown more than 3 hours before its game said "Wait: place after"
a time. A look back over Nov 30 to Dec 20 found 79% of those picks were gone by the suggested time,
the early picks at first sight did +$8.40 over 346, and picks first shown in the last 3 hours did
-$4.07 over 87, 1 share after fees. The wait is off; this Record card keeps comparing the two:
every Bet now player pick since Nov 30, split by how long before its game it first showed on Bet
now, 1 share each at that first price, after the fee. Each side is judged at 100 finished picks.
Read-only: nothing is ordered.
"""
from datetime import datetime, timezone

SINCE = "2026-11-30"
HOURS = 3
NAME = "Player picks: shown early vs late"


def _t(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def stats(db, cfg):
    """{'early': {...}, 'late': {...}}: finished, won, the app's expected wins, dollars at 1 share
    after the fee, still open; plus first and last game day."""
    from .learning import practice_reason
    out = {k: {"n": 0, "won": 0, "exp": 0.0, "pnl": 0.0, "open": 0} for k in ("early", "late")}
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    first = last = None
    for r in db.q("""SELECT * FROM picks WHERE category='props' AND market_date >= ?""", (SINCE,)):
        r = dict(r)
        st = starts.get(r["ticker"])
        if not st or not r.get("created_at") or practice_reason(r, cfg):
            continue
        try:
            hours = (_t(st) - _t(r["created_at"])).total_seconds() / 3600
        except (TypeError, ValueError):
            continue
        if hours < 0:
            continue
        d = out["early" if hours >= HOURS else "late"]
        if r["result"] in ("won", "lost"):
            d["n"] += 1
            d["won"] += r["result"] == "won"
            d["exp"] += r["prob"] or 0
            d["pnl"] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)
            day = str(r["market_date"])[:10]
            first = day if not first or day < first else first
            last = day if not last or day > last else last
        elif not r["result"]:
            d["open"] += 1
    for d in out.values():
        d["pnl"], d["exp"] = round(d["pnl"], 2), round(d["exp"], 1)
    out["first"], out["last"] = first, last
    return out
