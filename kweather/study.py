"""Temporary study (Dec 13): prop picks in thin markets vs not."""
from collections import defaultdict


def run_study(db, cfg, out):
    db.x("CREATE TEMP TABLE pr AS SELECT ticker, side, price, fee, result, run_id, created_at FROM picks "
         "WHERE category='props' AND result IN ('won','lost')")
    db.x("CREATE TEMP TABLE ms AS SELECT m.run_id, m.ticker, m.yes_bid, m.yes_ask, m.no_bid, m.no_ask, m.volume "
         "FROM market_snapshots m WHERE m.category='props' AND m.ticker IN (SELECT ticker FROM pr)")
    db.x("CREATE INDEX ms_i ON ms(ticker, run_id)")
    rows = db.q("""SELECT pr.*, ms.yes_bid, ms.yes_ask, ms.no_bid, ms.no_ask, ms.volume FROM pr
                   LEFT JOIN ms ON ms.ticker=pr.ticker AND ms.run_id=pr.run_id""")
    g = defaultdict(lambda: [0, 0, 0.0, 0.0])
    seen = set()
    for r in rows:
        key0 = (r["ticker"], r["side"])
        if key0 in seen:
            continue
        seen.add(key0)
        series = str(r["ticker"]).split("-")[0]
        side = r["side"]
        ask, bid, vol = r[f"{side}_ask"], r[f"{side}_bid"], r["volume"]
        if ask is None and vol is None:
            th = "nodata"
        else:
            bits = []
            if not bid:
                bits.append("nobid")
            elif ask is not None and ask - bid >= 0.05 - 1e-9:
                bits.append("spread")
            if vol is not None and vol < 100:
                bits.append("lowvol")
            th = "+".join(bits) or "ok"
        thin = "thin" if th not in ("ok", "nodata") else th
        cost = (r["price"] or 0) + (r["fee"] or 0)
        won = r["result"] == "won"
        pnl = (1 - cost) if won else -cost
        recent = "sinceDec5" if str(r["created_at"])[:10] >= "2026-12-05" else "before"
        for k in ((series, side, thin, "all"), (series, side, th, "all"), (series, side, thin, recent),
                  ("allprops", side, thin, "all")):
            x = g[k]
            x[0] += 1; x[1] += won; x[2] += pnl; x[3] += r["price"] or 0
    print("=== STUDY thin props ===")
    for k in sorted(g):
        n, w, pnl, pr = g[k]
        if n >= 8:
            print(f"{'/'.join(k)}: n={n} won={w} priced={pr/n*100:.0f}% pnl/share={pnl/n*100:+.1f}c")
    print("=== END STUDY ===")
