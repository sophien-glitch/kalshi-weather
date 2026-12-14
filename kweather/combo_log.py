"""Combos the app builds, tracked as practice (Dec 14, her question: "it builds combos daily,
so why wouldn't it store that track record?").

Until now the combos under Build your own were worked out each time the page was made and
never saved, so Record's Combos row only counted Kalshi's own combo markets the app found
cheap (1 of 1). Now every combo shown there, with an edge or safer, is logged once at the
price first shown: its legs' Kalshi prices multiplied, which is the best case (a combo built
on Kalshi usually costs more). 1 share after Kalshi's fee. It's lost as soon as one leg loses
and won once every leg has won. Nothing is bet.
"""
import json

from .fees import fee_per_contract

SCHEMA = """CREATE TABLE IF NOT EXISTS built_combos (
  id INTEGER PRIMARY KEY, day TEXT, kind TEXT, legs_key TEXT, created_at TEXT, legs_json TEXT,
  price REAL, fee REAL, chance REAL, edge REAL, result TEXT, settled_at TEXT, pnl_dollars REAL,
  UNIQUE (kind, legs_key))"""

KINDS = (("edge", "Combos the app builds, with an edge"), ("safer", "Safer combos the app builds"))


def legs_key(c):
    return ",".join(sorted(f"{l['ticker']}:{l['side']}" for l in c["legs"]))


def record(db, built, safer, now_iso, rate=0.07, stake=10):
    """Logs each combo shown ({day: [combo]} from builds.build_combos and build_safer) once,
    at its first price. Returns how many were new."""
    db.x(SCHEMA)
    new = 0
    keep = ("ticker", "side", "prob", "price", "category", "label", "market_date")
    for kind, byday in (("edge", built or {}), ("safer", safer or {})):
        for day, combos in byday.items():
            if day is None:
                continue   # Build your own only lists combos with a date
            for c in combos or []:
                key = legs_key(c)
                if db.q("SELECT 1 FROM built_combos WHERE kind=? AND legs_key=?", (kind, key)):
                    continue
                price = 1.0
                for l in c["legs"]:
                    price *= float(l["price"])
                legs = [{k: dict(l).get(k) for k in keep} for l in c["legs"]]
                db.x("""INSERT OR IGNORE INTO built_combos
                        (day, kind, legs_key, created_at, legs_json, price, fee, chance, edge)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (day.isoformat() if hasattr(day, "isoformat") else day, kind, key, now_iso,
                      json.dumps(legs, default=str), round(price, 4),
                      fee_per_contract(round(price, 2), stake, rate), c.get("chance"), c.get("edge")))
                new += 1
    return new


def settle(db, now_iso):
    """Grades open combos from the legs' Kalshi results. Returns how many were graded."""
    db.x(SCHEMA)
    res, graded = {}, 0
    for r in db.q("SELECT * FROM built_combos WHERE result IS NULL"):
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
        cost = (r["price"] or 0) + (r["fee"] or 0)
        if any(o is False for o in outs):
            result, pnl = "lost", -cost
        elif all(o is True for o in outs):
            result, pnl = "won", 1 - cost
        else:
            continue
        db.x("UPDATE built_combos SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             (result, now_iso, round(pnl, 4), r["id"]))
        graded += 1
    return graded


def stats(db):
    """{kind: {"n", "won", "pnl" (1 share each, after the fee), "open", "first"}}."""
    db.x(SCHEMA)
    out = {k: {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "first": None} for k, _ in KINDS}
    for r in db.q("SELECT kind, day, created_at, result, pnl_dollars FROM built_combos"):
        d = out.setdefault(r["kind"], {"n": 0, "won": 0, "pnl": 0.0, "open": 0, "first": None})
        first = str(r["created_at"] or "")[:10]
        if first and (d["first"] is None or first < d["first"]):
            d["first"] = first
        if r["result"] in ("won", "lost"):
            d["n"] += 1
            d["won"] += r["result"] == "won"
            d["pnl"] += r["pnl_dollars"] or 0
        else:
            d["open"] += 1
    return out
