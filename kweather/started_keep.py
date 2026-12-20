"""Bet now picks kept after the game starts (Dec 18, her yes).

Before this, a pick left Bet now at the first update within 10 minutes of its game's listed
start, and the page took it off 5 minutes after the start. Her Dec 18 ask: 20 minutes into a
game still feels like a fair time to bet, as long as the pick isn't already decided (the Dec 15
rule came from a "5+ points" pick still showing after the player had scored 5).

The Dec 18 study of 2,577 finished picks (1 share each, after Kalshi's fee) found that picks
whose Kalshi price stayed within 3 cents of the last price before the game did about as well as
the app expected for the first 30 minutes (10 to 30 minutes in: 92 picks, 75 won against 79
expected, -$0.07), while picks that still looked good only because the price had fallen more
than 3 cents lost badly (732 picks, 406 won against 557 expected, -$31.40). A price that stays
put says the game hasn't changed the odds much yet.

So a pick that was on Bet now before its game (a regular, thin-day or likely pick) stays there for picks.started_keep_minutes (30)
after the listed start, while Kalshi's price is within picks.started_keep_cents (3) of the last
price before the game and the pre-game chance still beats the price after the fee. The app's
chance stays its pre-game number. The page's live prices take the pick off sooner if the price
moves. Each pick shown this way after its start is logged once (this table, at the price then)
and graded at 1 share after the fee, so Record can judge the rule on its own at 100 picks.
Read-only: nothing is ordered.
"""
from datetime import datetime, timedelta, timezone

from .fees import fee_per_contract, taker_fee_total

SCHEMA = """CREATE TABLE IF NOT EXISTS started_keep (
  id INTEGER PRIMARY KEY, ticker TEXT, side TEXT, category TEXT, label TEXT, market_date TEXT,
  logged_at TEXT, mins_in INTEGER, tip_price REAL, price REAL, prob REAL, fee REAL,
  result TEXT, settled_at TEXT, pnl_dollars REAL, UNIQUE (ticker, side))"""

NAME = "Bet now picks kept after the game starts"
SINCE = "2026-12-18"
STARTED = "the game has started"   # the skip reason sports.py and props.py give once a game is near
EARLY_MIN = 10                     # ...which they give from 10 minutes before the listed start


def settings(cfg):
    pc = (cfg or {}).get("picks") or {}
    return {"minutes": int(pc.get("started_keep_minutes", 30)), "cents": int(pc.get("started_keep_cents", 3)),
            "rate": float(pc.get("fee_rate", 0.07)),
            "likely_cap": float((pc.get("likely") or {}).get("max_trusted_prob", 0.97))}


def _when(s):
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def start_of(ticker, starts):
    """The listed start of this market's game: its own, or the earliest on the same game."""
    from .gameday import game_key
    t = _when((starts or {}).get(ticker))
    if t:
        return t
    k = game_key(ticker)
    if not k:
        return None
    same = [_when(v) for tk, v in (starts or {}).items() if game_key(tk) == k]
    same = [x for x in same if x]
    return min(same) if same else None


def kept(db, cfg, run, earlier, starts):
    """The rows of `earlier` (this run's flagged=0 picks) to put back on Bet now: games that
    started (or are within 10 minutes of it) less than `minutes` ago, whose last evaluation before
    the start was a pick (flagged=1), with Kalshi's price now within `cents` of the last price
    before the start and the pre-game chance still ahead of it after the fee. Each returned row is
    a dict like the pick rows, with prob, fee and ev_cents from the pre-game chance, plus
    `tip_price` and `mins_in`."""
    s = settings(cfg)
    now = _when(run["started_at"]) if run else None
    if not now or not earlier:
        return []
    out = []
    for r in earlier:
        if r.get("skip_reason") != STARTED or r.get("price") is None:
            continue
        st = start_of(r["ticker"], starts)
        if not st or not (st - timedelta(minutes=EARLY_MIN) <= now < st + timedelta(minutes=s["minutes"])):
            continue
        evs = db.q("""SELECT evaluated_at, prob, price, flagged, skip_reason, reason, ev_cents FROM evaluations
                      WHERE ticker=? AND side=? ORDER BY evaluated_at DESC LIMIT 40""", (r["ticker"], r["side"]))
        before = [e for e in evs if (_when(e["evaluated_at"]) or now) <= st and e["price"] is not None]
        pre = next((e for e in before if e["skip_reason"] != STARTED), None)
        if not pre or pre["flagged"] not in (1, 2) or not before:
            continue   # Dec 19 fix: likely picks (flagged 2) are on Bet now too
        tip = before[0]["price"]
        price = r["price"]
        if abs(price - tip) * 100 > s["cents"] + 1e-6:
            continue
        fee = fee_per_contract(price, 10, s["rate"])
        # A likely pick's gain counts its chance as no more than the cautious cap, as flag.py does.
        prob = min(pre["prob"], s["likely_cap"]) if pre["flagged"] == 2 else pre["prob"]
        ev = (prob - price - fee) * 100
        if ev <= 0:
            continue
        d = dict(r)
        d.update(prob=pre["prob"], fee=fee, ev_cents=ev, flagged=pre["flagged"], skip_reason=None,
                 reason=pre["reason"] or r.get("reason"), tip_price=tip,
                 mins_in=int((now - st).total_seconds() // 60), started_keep=True)
        out.append(d)
    return out


def record(db, g, now=None):
    """Logs each kept pick that showed on Bet now (not practice only) after its listed start, once,
    at Kalshi's price then. A kept pick she already holds sits under You have instead of Bet now,
    and counts the same. Returns how many were new."""
    now = now or datetime.now(timezone.utc)
    db.x(SCHEMA)
    rows = {(p["ticker"], p["side"]): p for p in list((g or {}).get("picks") or []) + list((g or {}).get("likely") or [])
            if isinstance(p, dict) and p.get("started_keep")}
    n0 = db.q("SELECT COUNT(*) AS n FROM started_keep")[0]["n"]
    for c in ((g or {}).get("_audit") or {}).get("cards") or []:
        p = rows.get((c.get("tk"), c.get("side")))
        # Dec 19 fix: thin-day ("small") and likely cards are on Bet now too; the first version
        # logged regular picks only, so the two kept on Dec 18 (both thin-day) were missed.
        # Dec 20 fix: a kept pick she already holds shows under You have, not Bet now; the row
        # skipped those, so the four kept on Dec 19 (all held) were missed.
        if not p or c.get("pane") not in ("now", "have") or c.get("card") not in ("pick", "small", "likely") or c.get("practice"):
            continue
        if p["mins_in"] < 0:
            continue   # the game hasn't reached its listed start yet: an ordinary pick still
        db.x("""INSERT OR IGNORE INTO started_keep (ticker, side, category, label, market_date, logged_at,
                      mins_in, tip_price, price, prob, fee) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                   (p["ticker"], p["side"], p["category"], p["label"], p["market_date"],
                    now.isoformat(timespec="seconds"), p["mins_in"], p["tip_price"], p["price"], p["prob"],
                    taker_fee_total(p["price"], 1, 0.07)))
    db.commit()
    return db.q("SELECT COUNT(*) AS n FROM started_keep")[0]["n"] - n0


def stats(db):
    """1 share each, after Kalshi's fee: finished, won, expected wins, money, still waiting."""
    out = {"n": 0, "won": 0, "exp": 0.0, "pnl": 0.0, "open": 0, "logged": 0}
    try:
        db.x(SCHEMA)
        rows = db.q("SELECT result, prob, pnl_dollars FROM started_keep WHERE market_date >= ?", (SINCE,))
    except Exception:
        return out
    for r in rows:
        out["logged"] += 1
        if r["result"] in ("won", "lost", "void"):
            out["n"] += 1
            out["won"] += r["result"] == "won"
            out["exp"] += r["prob"] or 0
            out["pnl"] += r["pnl_dollars"] or 0
        else:
            out["open"] += 1
    out["pnl"], out["exp"] = round(out["pnl"], 2), round(out["exp"], 1)
    return out
