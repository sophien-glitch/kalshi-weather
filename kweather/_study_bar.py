"""Temporary study (Dec 16): app-pick aggregates for the progress-bar mockup. Practice picks only."""
from collections import defaultdict
from datetime import datetime, timezone, date


def run(db, cfg):
    from . import learning as L
    from .closing import _eastern_date
    now = datetime.now(timezone.utc)
    today = date.fromisoformat(_eastern_date(now.isoformat()) or now.date().isoformat())
    ps = L.practice_summary(db, cfg, now)
    kh = L.kind_health(db, cfg, now)
    rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL")
    first_g, first_k, price_g = {}, {}, defaultdict(list)
    for r in rows:
        md = str(r["market_date"] or "")[:10]
        if not md:
            continue
        why = L.practice_reason(r, cfg)
        if why:
            first_g[why] = min(first_g.get(why, md), md)
        try:
            k = L.pick_group(r)
            first_k[k] = min(first_k.get(k, md), md)
        except Exception:
            pass
    print("##### STUDY BAR #####")
    print("today", today, "last_day", ps.get("last_day"), "week_from", ps.get("week_from"), "from", ps.get("from"), "to", ps.get("to"))
    for name, st in (("live", ps["live"]), ("practice", ps["practice"]), ("all", ps["all"]), ("ever", ps["ever"])):
        print("SUM", name, st["n"], st["won"], round(st["pnl"], 2))
    def days(f):
        return (today - date.fromisoformat(f)).days if f else None
    print("-- practice groups (3 weeks) --")
    for k, st in sorted(ps["groups"].items(), key=lambda kv: -kv[1]["n"]):
        print(f"G | {k[:50]:50} | n {st['n']:4} won {st['won']:4} {st['avg_cents']:+.1f}c ${st['pnl']:+.2f} | {st['label']:16} | first {first_g.get(k)} days {days(first_g.get(k))}")
    print("-- kinds on Bet now (3 weeks) --")
    for k, st in sorted(kh.items(), key=lambda kv: -kv[1]["n"]):
        if not st.get("live") or k == "weather":
            continue
        print(f"K | {st['name'][:50]:50} | n {st['n']:4} won {st['won']:4} {st['avg_cents']:+.1f}c ${st['pnl']:+.2f} | {st['label']:16} | first {first_k.get(k)} days {days(first_k.get(k))}")
    print("-- lately --")
    lat = ps.get("lately") or {}
    for k, d in sorted(lat.items(), key=lambda kv: -kv[1]["week"]["n"]):
        print(f"L | {k[:50]:50} | last {d['last']['n']}/{d['last']['won']} ${d['last']['pnl']:+.2f} | week {d['week']['n']}/{d['week']['won']} ${d['week']['pnl']:+.2f}")
    # rebounds Yes last-7-days average price
    if ps.get("last_day"):
        for k in list(lat)[:0]:
            pass
        pr = defaultdict(list)
        for r in rows:
            md = str(r["market_date"] or "")[:10]
            if ps["week_from"] <= md <= ps["last_day"]:
                why = L.practice_reason(r, cfg) or "__live__"
                pr[why].append(float(r["price"]))
        for k, v in sorted(pr.items(), key=lambda kv: -len(kv[1]))[:10]:
            print(f"P | {k[:50]:50} | avg price {100 * sum(v) / len(v):.1f}c over {len(v)}")
    print("##### END #####")
