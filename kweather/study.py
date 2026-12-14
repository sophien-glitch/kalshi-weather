"""Temporary study (Dec 14): why player props carry 'Not beating Kalshi'. Practice picks only."""
import math
from collections import defaultdict
from .market_check import scorecard, _close_price


def _st(rows):
    n = len(rows)
    if not n:
        return "n=0"
    cost = [float(r["price"]) + float(r["fee"] or 0) for r in rows]
    w = sum(r["result"] == "won" for r in rows)
    pnl = sum((1 - c) if r["result"] == "won" else -c for r, c in zip(rows, cost))
    var = sum(c * (1 - c) for c in cost)
    z = (w - sum(cost)) / math.sqrt(var) if var else 0
    ev = sum(float(r["ev_cents"] or 0) for r in rows) / n
    mv = [m for m in (r["_mv"] for r in rows) if m is not None]
    mvs = f" move {100*sum(mv)/len(mv):+.1f}c/{len(mv)}" if mv else ""
    return (f"n={n} won={w} rate={w/n:.0%} paid={sum(float(r['price']) for r in rows)/n:.0%} "
            f"app={sum(float(r['prob'] or 0) for r in rows)/n:.0%} pnl/sh={pnl/n*100:+.1f}c tot={pnl:+.2f} z={z:+.1f} claimed={ev:+.1f}c{mvs}")


def run_study(db, cfg, _):
    print("STUDY ---- category scorecard")
    for c, d in scorecard(db).items():
        print("STUDY", c, d.get("n"), d.get("won"), round(d.get("pnl", 0), 2), round(d.get("z", 0), 2),
              round(d.get("move_cents") or 0, 2), d.get("moves_n"), d["verdict"])
    rows = [dict(r) for r in db.q("""SELECT category, ticker, side, price, fee, prob, ev_cents, tier, result,
                created_at FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL
                AND category IN ('props','sports')""")]
    for r in rows:
        cp = _close_price(db, r["ticker"], r["side"], r["created_at"])
        r["_mv"] = None if cp is None else cp - r["price"]
        r["k"] = f"{r['category']}|{r['ticker'].split('-')[0]}|{r['side']}"
    print("STUDY ---- props all", _st([r for r in rows if r["category"] == "props"]))
    print("STUDY ---- props since Dec 6", _st([r for r in rows if r["category"] == "props" and r["created_at"] >= "2026-12-06"]))
    by = defaultdict(list)
    for r in rows:
        by[r["k"]].append(r)
    for k, rs in sorted(by.items(), key=lambda x: -len(x[1])):
        if len(rs) < 15:
            continue
        print("STUDY", k, "ALL", _st(rs))
        print("STUDY", k, "DEC6+", _st([r for r in rs if r["created_at"] >= "2026-12-06"]))
    for k in ("props|KXNBAPTS|yes", "props|KXNBA3PT|yes"):
        rs = by.get(k, [])
        for tier in ("edge", "eight", "smaller", "likely", "paused", None):
            sub = [r for r in rs if r["tier"] == tier]
            if sub:
                print("STUDY", k, "tier", tier, _st(sub))
        for lo, hi in ((0, 5), (5, 8), (8, 12), (12, 99)):
            sub = [r for r in rs if lo <= float(r["ev_cents"] or 0) < hi]
            print("STUDY", k, f"edge {lo}-{hi}c", _st(sub))
        for lo, hi in ((0, .5), (.5, .75), (.75, .9), (.9, 1.01)):
            sub = [r for r in rs if lo <= float(r["price"]) < hi]
            print("STUDY", k, f"price {lo}-{hi}", _st(sub))
    # Picks that would carry the tag on Bet now: tier edge/eight (kind 'pick'), props
    tagged = [r for r in rows if r["category"] == "props" and r["tier"] in ("edge", "eight", None)]
    print("STUDY tagged-type props (edge tier) ALL", _st(tagged))
    print("STUDY tagged-type props (edge tier) DEC6+", _st([r for r in tagged if r["created_at"] >= "2026-12-06"]))
