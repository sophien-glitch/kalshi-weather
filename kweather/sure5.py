"""Five sure things, practice only (Dec 5).

Once a day, after a set time (4 PM US Eastern by default), the app logs one combo made of
the five bets it rates likeliest to win that day: the app gives each at least 90% and Kalshi
prices it 85 to 97¢, each from a different game that hasn't started. The combo's price is the
legs' prices multiplied together, so it's the best case: a real Kalshi combo is quoted by
market makers and usually costs more than that. The same five legs are also graded as five
single bets, so the Record tab can show which way did better. 1 share, after Kalshi's fee.
Never on Bet now. Nothing is bet.

Why practice only: a Dec 5 check of Kalshi's 85-97¢ favorites over 9 game days found all
five legs won only 46% of the time, and as 5-leg combos they lost about 26¢ per $1 against
about 4¢ as singles. Legs the app rated 90%+ came out about even, so they get a trial here.
"""
import json
from datetime import datetime, timedelta, timezone

from .builds import _game
from .fees import fee_per_contract

SCHEMA = """CREATE TABLE IF NOT EXISTS sure5_practice (
  id INTEGER PRIMARY KEY, day TEXT UNIQUE, created_at TEXT, legs_json TEXT, price REAL, fee REAL,
  singles_cost REAL, result TEXT, settled_at TEXT, pnl_dollars REAL, singles_won INTEGER,
  singles_pnl REAL)"""


def _et():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:
        return timezone(timedelta(hours=-5))


def _when(ts):
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def settings(cfg):
    s = ((cfg.get("combos") or {}).get("sure5")) or {}
    return {"enabled": bool(s.get("enabled")), "legs": int(s.get("legs", 5)),
            "min_prob": float(s.get("min_prob", 0.90)),
            "min_price": float(s.get("min_price_cents", 85)) / 100,
            "max_price": float(s.get("max_price_cents", 97)) / 100,
            "after_et": str(s.get("after_et", "16:00"))}


def choose_legs(rows, starts, now, n=5):
    """The n likeliest legs for today, one per game, from evaluation rows already filtered to
    the chance and price range. Each game must start after `now`, on now's US Eastern date.
    Likeliest by the app's chance, then by how far the chance sits above Kalshi's price."""
    et = _et()
    today = now.astimezone(et).date()
    best = {}
    for r in rows:
        start = _when(starts.get(r["ticker"]))
        if start is None or start <= now + timedelta(minutes=10) or start.astimezone(et).date() != today:
            continue
        g = _game(r["ticker"])
        key = (r["prob"], r["prob"] - r["price"])
        if g not in best or key > best[g][0]:
            best[g] = (key, dict(r, start=start.isoformat()))
    legs = [v for _, v in sorted(best.values(), key=lambda kv: kv[0], reverse=True)][:n]
    return legs if len(legs) == n else []


def record_sure5(up, run_id):
    """Logs today's practice combo once, at the first run after the set time that finds five
    legs. Returns 1 when one was logged, else 0."""
    s = settings(up.cfg)
    if not s["enabled"]:
        return 0
    up.db.x(SCHEMA)
    now = _when(up.now_iso) or datetime.now(timezone.utc)
    local = now.astimezone(_et())
    hh, mm = (int(x) for x in s["after_et"].split(":"))
    if (local.hour, local.minute) < (hh, mm):
        return 0
    day = local.date().isoformat()
    if up.db.q("SELECT 1 FROM sure5_practice WHERE day=?", (day,)):
        return 0
    rows = [dict(r) for r in up.db.q(
        """SELECT ticker, event_ticker, category, city, label, side, prob, price, market_date
           FROM evaluations WHERE run_id=? AND category IN ('props','sports') AND prob >= ?
           AND price >= ? AND price <= ? AND prob >= price
           AND (skip_reason IS NULL OR skip_reason LIKE 'expected gain%')""",
        (run_id, s["min_prob"], s["min_price"], s["max_price"]))]
    if not rows:
        return 0
    starts = {r["ticker"]: r["start"] for r in up.db.q("SELECT ticker, start FROM market_starts")}
    legs = choose_legs(rows, starts, now, s["legs"])
    if not legs:
        return 0
    rate = float(up.cfg["picks"].get("fee_rate", 0.07))
    stake = int(up.cfg["picks"].get("paper_stake", 10))
    price = 1.0
    for l in legs:
        price *= l["price"]
    singles_cost = sum(l["price"] + fee_per_contract(l["price"], stake, rate) for l in legs)
    keep = ("ticker", "event_ticker", "category", "city", "label", "side", "prob", "price", "market_date", "start")
    up.db.x("""INSERT OR IGNORE INTO sure5_practice (day, created_at, legs_json, price, fee, singles_cost)
               VALUES (?,?,?,?,?,?)""",
            (day, up.now_iso, json.dumps([{k: l.get(k) for k in keep} for l in legs], default=str),
             round(price, 4), fee_per_contract(round(price, 2), stake, rate), round(singles_cost, 4)))
    return 1


def settle_sure5(db, now_iso, rate=0.07, stake=10):
    """Grades open practice combos from the legs' Kalshi results: lost as soon as one leg
    loses, won once all five have won. The singles comparison waits for every leg."""
    db.x(SCHEMA)
    res = {}
    graded = 0
    for r in db.q("SELECT * FROM sure5_practice WHERE result IS NULL OR singles_pnl IS NULL"):
        try:
            legs = json.loads(r["legs_json"] or "[]")
        except ValueError:
            continue
        if not legs:
            continue
        outs = []
        for l in legs:
            t = l.get("ticker")
            if t not in res:
                q = db.q("SELECT result FROM settlements WHERE ticker=?", (t,))
                res[t] = q[0]["result"] if q else None
            outs.append(None if res[t] not in ("yes", "no") else res[t] == l.get("side"))
        upd = {}
        cost = (r["price"] or 0) + (r["fee"] or 0)
        if r["result"] is None:
            if any(o is False for o in outs):
                upd.update(result="lost", pnl_dollars=round(-cost, 4))
            elif all(o is True for o in outs):
                upd.update(result="won", pnl_dollars=round(1 - cost, 4))
        if r["singles_pnl"] is None and all(o is not None for o in outs):
            pnl = 0.0
            for l, o in zip(legs, outs):
                c = (l.get("price") or 0) + fee_per_contract(l.get("price") or 0, stake, rate)
                pnl += (1 - c) if o else -c
            upd.update(singles_won=sum(1 for o in outs if o), singles_pnl=round(pnl, 4))
        if upd:
            if "result" in upd:
                upd["settled_at"] = now_iso
                graded += 1
            sets = ", ".join(f"{k}=?" for k in upd)
            db.x(f"UPDATE sure5_practice SET {sets} WHERE id=?", (*upd.values(), r["id"]))
    return graded


def stats(db, today=None):
    """{"n", "won", "pnl", "cost", "singles_n", "singles_pnl", "singles_cost", "open",
    "first", "today": row or None}. pnl and cost are for 1 share of each combo; the singles
    figures are the same legs bought one share each."""
    db.x(SCHEMA)
    out = {"n": 0, "won": 0, "pnl": 0.0, "cost": 0.0, "singles_n": 0, "singles_pnl": 0.0,
           "singles_cost": 0.0, "open": 0, "first": None, "today": None}
    for r in db.q("SELECT * FROM sure5_practice ORDER BY day"):
        r = dict(r)
        try:
            r["legs"] = json.loads(r.get("legs_json") or "[]")
        except ValueError:
            r["legs"] = []
        if r.get("day") and (out["first"] is None or r["day"] < out["first"]):
            out["first"] = r["day"]
        if today and r.get("day") == today:
            out["today"] = r
        if r.get("result") in ("won", "lost"):
            out["n"] += 1
            out["won"] += r["result"] == "won"
            out["pnl"] += r.get("pnl_dollars") or 0
            out["cost"] += (r.get("price") or 0) + (r.get("fee") or 0)
        else:
            out["open"] += 1
        if r.get("singles_pnl") is not None:
            out["singles_n"] += 1
            out["singles_pnl"] += r["singles_pnl"]
            out["singles_cost"] += r.get("singles_cost") or 0
    return out
