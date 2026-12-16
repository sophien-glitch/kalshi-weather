"""Is the app beating Kalshi? For every practice pick, compare three things:

* what Kalshi charged when the app picked it (the market's own chance),
* what Kalshi charged for the same side the last time the app looked before
  the market closed (did the price move toward the pick or away from it?),
* how it actually turned out.

A pick that wins more often than its price said, or whose price moves its way
before the close, is evidence the app knows something Kalshi didn't. Small
samples prove little either way, so each category also says how sure that is."""
import math
from collections import defaultdict

from . import closing

NAMES = {"weather": "Weather", "sports": "Games", "props": "Player props", "combo": "Combos",
         "points_yes": "NBA points Yes (part of Player props)"}


def _close_price(db, ticker, side, created_at):
    """Kalshi's price on the pick's side the last time the app priced it after picking it.
    When the game's start is known, that's the last read before the start (closing.py),
    so prices during the game, which already know part of the result, never count."""
    if closing.start_of(db, ticker):
        return closing.closing_price(db, ticker, side)
    r = db.q("""SELECT price FROM evaluations WHERE ticker=? AND side=? AND evaluated_at>=? AND price IS NOT NULL
                ORDER BY evaluated_at DESC LIMIT 1""", (ticker, side, created_at or ""))
    if r:
        return r[0]["price"]
    # Only the other side was priced later: its buy price leaves roughly this side's sell price.
    r = db.q("""SELECT price FROM evaluations WHERE ticker=? AND side<>? AND evaluated_at>=? AND price IS NOT NULL
                ORDER BY evaluated_at DESC LIMIT 1""", (ticker, side, created_at or ""))
    return None if not r else 1 - r[0]["price"]


def _add(c, p, move):
    if p["result"] in ("won", "lost"):
        w = 1 if p["result"] == "won" else 0
        c["n"] += 1
        c["won"] += w
        c["paid"] += p["price"]
        c["app"] += p["prob"] or 0
        c["pnl"] += (p["pnl_dollars"] or 0) / (p["stake"] or 1)  # Dec 16: 1 share, like the rest of Record
        c["fees"] += p["fee"] or 0
        c["brier_app"] += ((p["prob"] or 0) - w) ** 2
        c["brier_mkt"] += (p["price"] - w) ** 2
        if move is not None:
            c["moves"].append(move)
    elif move is not None:
        c["open_moves"].append(move)


def scorecard(db):
    """{category: {...}} over settled practice picks, plus open picks' price moves."""
    out = defaultdict(lambda: {"n": 0, "won": 0, "paid": 0.0, "app": 0.0, "pnl": 0.0, "fees": 0.0,
                               "moves": [], "open_moves": [], "brier_app": 0.0, "brier_mkt": 0.0})
    rows = db.q("""SELECT category, ticker, side, prob, price, fee, result, pnl_dollars, stake, created_at
                   FROM picks WHERE price IS NOT NULL""")
    from .kinds import same_market, series_of
    for p in rows:
        close = _close_price(db, p["ticker"], p["side"], p["created_at"])
        move = None if close is None else close - p["price"]
        keys = [p["category"] or "other"]
        # Dec 16: the one Ahead kind gets its own row too (it stays inside Player props).
        if series_of(same_market(p["ticker"])) == "KXNBAPTS" and (p["side"] or "").lower() == "yes":
            keys.append("points_yes")
        for key in keys:
            _add(out[key], p, move)
    res = {}
    for cat, c in out.items():
        n = c["n"]
        d = {"name": NAMES.get(cat, cat.title()), "n": n, "won": c["won"], "pnl": round(c["pnl"], 2),
             "open_n": len(c["open_moves"])}
        if n:
            d["win_rate"] = c["won"] / n
            d["kalshi_said"] = c["paid"] / n
            d["app_said"] = c["app"] / n
            # Wins beyond what the prices implied, in standard errors (a rough 'how sure').
            sd = math.sqrt(max(1e-9, (c["paid"] / n) * (1 - c["paid"] / n) / n))
            d["edge"] = d["win_rate"] - d["kalshi_said"]
            d["z"] = d["edge"] / sd
            d["app_error"] = c["brier_app"] / n
            d["kalshi_error"] = c["brier_mkt"] / n
        mv = c["moves"] + c["open_moves"]
        if mv:
            d["move_cents"] = 100 * sum(mv) / len(mv)
            d["moved_our_way"] = sum(1 for m in mv if m > 0.005) / len(mv)
            d["moves_n"] = len(mv)
        d["verdict"] = verdict(d)
        res[cat] = d
    return res


def verdict(d):
    """Plain words, honest about small samples."""
    n = d.get("n", 0)
    mv = d.get("move_cents")
    if n < 20 and (mv is None or d.get("moves_n", 0) < 20):
        return "Too few results to tell yet"
    beat_results = n >= 20 and d.get("z", 0) >= 2 and d.get("pnl", 0) > 0
    lose_results = n >= 20 and (d.get("z", 0) <= -1 or d.get("pnl", 0) < 0)
    beat_moves = mv is not None and d.get("moves_n", 0) >= 20 and mv >= 1
    lose_moves = mv is not None and d.get("moves_n", 0) >= 20 and mv <= -1
    if beat_results and not lose_moves:
        return "Beating Kalshi so far"
    if lose_results or lose_moves:
        return "Not beating Kalshi: skip these or go tiny"
    if beat_moves:
        return "Prices tend to move its way, but results aren't clear yet"
    return "No clear edge over Kalshi yet"


def my_bets_vs_price(db):
    """Your bets held to the end: how often they won compared with the price you paid."""
    try:
        rows = db.q("""SELECT kind, price, status FROM bet_results
                       WHERE status IN ('won','lost') AND price IS NOT NULL""")
    except Exception:
        return {}
    out = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        k = out[r["kind"] or "other"]
        k[0] += 1
        k[1] += r["status"] == "won"
        k[2] += r["price"]
    return {k: {"n": n, "won": w, "win_rate": w / n, "paid": p / n} for k, (n, w, p) in out.items() if n}
