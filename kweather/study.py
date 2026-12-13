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


def run_study2(db, cfg):
    from . import digest
    from .digest import thin_market, big_gap, weak_categories, order_plan
    g = digest.gather(db, cfg)
    weak = weak_categories(g)
    print("=== STUDY2 weak categories:", sorted(weak), "===")
    for c, d in (g.get("vs_market") or {}).items():
        print("  vs_market", c, d.get("n"), d.get("verdict"), round(d.get("pnl", 0), 2))
    cut = float(cfg["picks"].get("long_shot_below", 0.5))
    for kind, lst in (("pick", g.get("picks") or []), ("likely", g.get("likely") or [])):
        for p in lst:
            t = str(p["ticker"])
            if not (t.startswith("KXNBAPTS") and p["side"] == "yes") and not t.startswith("KXNCAAW"):
                continue
            k = "small" if digest.is_smaller(p) else kind
            w = k not in ("small", "likely") and p["category"] in weak
            th = bool(thin_market(p, cfg))
            bg = big_gap(p, cfg)
            ls = p["prob"] < cut
            warn = bool(ls or w or th or bg)
            print(f"  {t} {p['side']} kind={k} tier={p['tier']} prob={p['prob']:.2f} price={p['price']:.2f} "
                  f"longshot={ls} weak={w} thin={th} gap={bg} shares={order_plan(p, cfg, k, warn)[0]}")
    print("=== END STUDY2 ===")
