"""Temporary study (Dec 13): game-winner picks by chance and league."""
from collections import defaultdict


def run_study(db, cfg, out):
    rows = db.q("""SELECT ticker, side, prob, price, fee, tier, result, created_at, market_date
                   FROM picks WHERE category='sports' AND result IN ('won','lost')""")
    print("=== STUDY game winners ===")
    groups = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for r in rows:
        series = str(r["ticker"]).split("-")[0]
        cost = (r["price"] or 0) + (r["fee"] or 0)
        won = r["result"] == "won"
        pnl = (1 - cost) if won else -cost
        band = "under50" if (r["prob"] or 0) < 0.5 else "50plus"
        recent = "sinceDec5" if str(r["market_date"] or r["created_at"])[:10] >= "2026-12-05" else "before"
        for key in (("all", band, recent), (series, band, "all"), ("all", band, "all"),
                    ("all", r["tier"] or "-", band), ("all", r["side"], band)):
            g = groups[key]
            g[0] += 1; g[1] += won; g[2] += pnl; g[3] += r["price"] or 0
    for k in sorted(groups):
        n, w, pnl, pr = groups[k]
        if n >= 5:
            print(f"{'/'.join(k)}: n={n} won={w} priced={pr/n*100:.0f}% pnl/share={pnl/n*100:+.1f}c total={pnl*100:+.0f}c")
    print("=== END STUDY ===")
