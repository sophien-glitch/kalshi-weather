"""Temporary (Dec 15): NBA points No over the last 3 weeks, practice picks only, 1 share after fee."""
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from .learning import kind_health, stats, _pnl


def run(db, cfg, out):
    try:
        kh = kind_health(db, cfg)
        out("== kind_health (last 3 weeks, practice) ==")
        for k, st in sorted(kh.items(), key=lambda x: -x[1]["n"]):
            out(f"{st['name']:<28} n={st['n']:4d} won={st['won']:4d} avg={st['avg_cents']:+6.2f}c z={st['z']:+5.2f} behind={st['behind']}")
        since = (datetime.now(timezone.utc) - timedelta(days=21)).isoformat(timespec="seconds")
        rows = db.q("""SELECT category, ticker, side, price, fee, ev_cents, result, created_at, tier FROM picks
                       WHERE result IN ('won','lost') AND created_at >= ? AND ticker LIKE 'KXNBAPTS-%' AND side='no'""", (since,))
        from .closing import practice_only
        groups = defaultdict(list)
        for r in rows:
            d = dict(r)
            p = float(r["price"])
            band = "<40" if p < .4 else "40-60" if p < .6 else "60-75" if p < .75 else "75-90" if p < .9 else "90+"
            groups["band " + band].append(r)
            try:
                groups["on Bet now" if not practice_only(d, cfg) else "practice only"].append(r)
            except Exception:
                groups["po-error"].append(r)
            groups["week " + str(r["created_at"])[:10][5:7] + "-" + str((datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00")).isocalendar()[1]))].append(r)
        out("== NBA points No, last 3 weeks ==")
        for k in sorted(groups):
            st = stats(groups[k])
            out(f"{k:<20} n={st['n']:4d} won={st['won']:4d} avg={st['avg_cents']:+6.2f}c z={st['z']:+5.2f} ev={st['ev_cents']:+5.2f}c")
    except Exception as e:
        out(f"tmp study failed: {e!r}")
