"""Two practice tests (Dec 24, her yes to the drawings). The Dec 24 practice study split
4,441 finished practice picks into Nov 20 to Dec 9 and Dec 10 to 23, and these two splits held
in both halves. Each test counts practice picks from Dec 24 and shows Nov 20 to Dec 23 as what it
is checking. 1 share each at the price shown, after Kalshi's fee. Neither changes Bet now.

1. Weather where 50+ shares are on offer ("depth"): weather picks split by how many shares Kalshi
   had on offer at the price when the pick first showed (picks.contracts_available).
2. NBA Yes props with 4+ sportsbooks ("books"): NBA Yes practice props split by how many
   sportsbooks priced the line, read from the pick's reason ("Going by 5 sportsbooks").
"""
import re

from .closing import _eastern_date

START = "2026-12-24"
HISTORY = ("2026-11-20", "2026-12-23")
VERDICT = "Jan 14"
DEPTH_NAME = "Weather where 50+ shares are on offer"
BOOKS_NAME = "NBA Yes props with 4+ sportsbooks"
MIN_SHARES = 50
MIN_BOOKS = 4
BOOKS = re.compile(r"(\d+) sportsbook")

# Each test's two rows, in the order the card shows them.
ROWS = {"depth": (("deep", "50+ shares on offer"), ("thin", "Under 50 shares")),
        "books": (("many", "4+ sportsbooks"), ("few", "2 or 3 sportsbooks"))}


def depth_side(r):
    """'deep' (50+ shares on offer), 'thin' (under 50) for a weather pick, else None."""
    if r["category"] != "weather" or r["contracts_available"] is None:
        return None
    return "deep" if float(r["contracts_available"]) >= MIN_SHARES else "thin"


def book_count(reason):
    m = BOOKS.search(str(reason or ""))
    return int(m.group(1)) if m else None


def books_side(r, cfg):
    """'many' (4+ sportsbooks), 'few' (2 or 3) for an NBA Yes practice prop, else None."""
    from .learning import practice_reason
    if r["category"] != "props" or r["side"] != "yes" or not str(r["ticker"] or "").startswith("KXNBA"):
        return None
    n = book_count(r["reason"])
    if n is None or n < 2:
        return None
    try:
        if practice_reason(r, cfg) is None and not str(r["ticker"]).startswith(STILL_COUNTED):
            return None
    except Exception:
        return None
    return "many" if n >= MIN_BOOKS else "few"


# Dec 25 (her yes): NBA rebounds Yes went back on Bet now, but this test started with it as a
# practice kind, so its picks keep counting here and the Nov 20 to Dec 23 rows stay the same.
STILL_COUNTED = ("KXNBAREB-",)


def _blank():
    return {"n": 0, "won": 0, "pnl": 0.0, "open": 0}


def _add(d, r):
    from .learning import _pnl
    if r["result"] in ("won", "lost"):
        if r["price"] is None:
            return
        d["n"] += 1
        d["won"] += r["result"] == "won"
        d["pnl"] += _pnl(r)
    elif r["result"] is None:
        d["open"] += 1


def stats(db, cfg):
    """{"depth"|"books": {"new"|"old": {side: {n, won, pnl, avg_cents, open}}}}. "new" is from
    START on, "old" is HISTORY, both by the Eastern day the pick first showed."""
    rows = db.q("SELECT * FROM picks WHERE category IN ('weather','props') AND created_at >= ?",
                (HISTORY[0],))
    out = {t: {w: {k: _blank() for k, _ in ROWS[t]} for w in ("new", "old")} for t in ROWS}
    for r in rows:
        day = _eastern_date(r["created_at"]) or str(r["created_at"])[:10]
        when = "new" if day >= START else ("old" if HISTORY[0] <= day <= HISTORY[1] else None)
        if not when:
            continue
        side = depth_side(r)
        if side:
            _add(out["depth"][when][side], r)
            continue
        side = books_side(r, cfg)
        if side:
            _add(out["books"][when][side], r)
    for t in out.values():
        for w in t.values():
            for d in w.values():
                d["pnl"] = round(d["pnl"], 4)
                d["avg_cents"] = d["pnl"] / d["n"] * 100 if d["n"] else 0.0
    return out
