"""Temporary study: practice results for a few kinds (practice data only)."""
from collections import defaultdict


def _band(p):
    p = (p or 0) * 100
    return "<50" if p < 50 else "50-70" if p < 70 else "70-80" if p < 80 else "80-90" if p < 90 else "90+"


def run_study(db, cfg, _):
    rows = db.q("""SELECT category, side, ticker, price, stake, result, pnl_dollars, settled_at, created_at
                   FROM picks WHERE result IS NOT NULL AND created_at >= '2026-11-20'""")
    g = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        s = str(r["ticker"] or "").split("-")[0]
        if s not in ("KXNFLREC", "KXNCAAWBGAME", "KXNCAAMBGAME", "KXNFLGAME", "KXNBAGAME"):
            continue
        wk = (r["settled_at"] or "")[:10]
        per = (r["pnl_dollars"] or 0) / max(r["stake"] or 1, 1)
        for k in ((s, r["side"], "band", _band(r["price"])), (s, r["side"], "day", wk), (s, r["side"], "all", "")):
            a = g[k]; a[0] += 1; a[1] += r["result"] == "won"; a[2] += per
    print("STUDY practice since Nov 20 (1 share):")
    for k in sorted(g):
        n, w, p = g[k]
        print(f"STUDY {k[0]} {k[1]} {k[2]} {k[3]}: {w}/{n} won, {p:+.2f}")
