"""Temporary study (Dec 15, branch only): the numbers for the Practice plan v3. App picks only,
never her account. 1 share after Kalshi's fee. Windows by game date (market_date)."""
from collections import defaultdict
from .closing import (coin_flip, too_pricey, stale_odds, before_game_day, form_against, game_start,
                      _when, use_db)
from .learning import health_kind, kind_name, kind_health, stats

W3 = ("2026-11-24", "2026-12-14")
W7 = ("2026-12-08", "2026-12-14")
N1 = ("2026-12-14", "2026-12-14")


def group(r, cfg):
    p = cfg.get("picks") or {}
    po = p.get("practice_only") or {}
    s = str(r["ticker"]).split("-")[0]
    cat, side = r["category"], r["side"]
    if cat == "weather":
        return "P", "Weather"
    if cat not in ("props", "sports"):
        return None
    if cat == "props" and side == "yes":
        shown = (p.get("shown_series") or {}).get("props-yes") or {}
        if s not in shown or (r["price"] or 0) < float(shown[s] or 0) - 1e-9:
            return "P", "Yes prop not shown: " + kind_name(health_kind(r))
    try:
        if coin_flip(r, cfg):
            return "P", "No props 40-60c"
        if too_pricey(r, po):
            return "P", "93c+ after fee"
        if cat == "props" and stale_odds(r, po):
            return "P", "NBA odds over 3h old"
        if cat == "props" and before_game_day(r, po):
            return "P", "NFL props before game day"
        if cat == "props" and form_against(r, po):
            return "P", "Recent games point the other way"
    except Exception as e:
        return "P", "rule error " + type(e).__name__
    if cat == "props" and side == "no":
        if s in (po.get("no_series") or []):
            return "P", kind_name(health_kind(r))
        floor = (po.get("no_series_from_cents") or {}).get(s)
        if floor is not None and (r["price"] or 0) * 100 >= float(floor) - 1e-9:
            return "P", "NFL receptions No 70c+"
        if s.startswith(tuple(po.get("morning_series") or ())):
            st, seen = game_start(r["ticker"]), _when(r["created_at"])
            if st is not None and seen is not None and (st - seen).total_seconds() / 3600 >= float(po.get("early_hours", 12)):
                return "P", "NBA No props 12h+ before tip"
            if st is None:
                return "P?", "NBA No (start unknown) " 
    if r["tier"] == "paused":
        return "P", "Paused smaller-bet types"
    if r["tier"] == "smaller":
        return "B", "Smaller bets (thin days)"
    if r["tier"] == "eight":
        return "B", "Picks from 8c"
    return "B", kind_name(health_kind(r))


def line(rs):
    if not rs:
        return "n    0"
    st = stats(rs)
    return f"n {st['n']:4} won {st['won']:4} {st['avg_cents']:+5.1f}c ${st['pnl']:+7.2f} z {st['z']:+4.1f}"


def run_study(db, cfg, out=print):
    out("##### STUDY v3 (branch only) #####")
    use_db(db)
    rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL""")
    tiers = defaultdict(int)
    for r in rows:
        tiers[(r["category"], r["tier"])] += 1
    out("tiers " + ", ".join(f"{k[0]}/{k[1]}:{v}" for k, v in sorted(tiers.items(), key=str)))
    by = defaultdict(lambda: defaultdict(list))
    allrows = defaultdict(list)
    for r in rows:
        md = str(r["market_date"] or "")[:10]
        g = group(r, cfg)
        allrows["all"].append(r)
        if W3[0] <= md <= W3[1]:
            allrows["w3"].append(r)
        if not g:
            continue
        for slot, (a, b) in (("w3", W3), ("w7", W7), ("n1", N1)):
            if a <= md <= b:
                by[g][slot].append(r)
        by[g]["all"].append(r)
    for k in ("all", "w3"):
        st = stats(allrows[k])
        out(f"TOTAL {k}: {line(allrows[k])} | at 10: ${sum((x['pnl_dollars'] or 0) for x in allrows[k]):+.2f}")
    for slot in ("w3", "w7", "n1", "all"):
        agg = defaultdict(list)
        for g, d in by.items():
            agg[g[0][0]].extend(d[slot])
        grouped = {id(x) for v in agg.values() for x in v}
        rest = [x for x in (allrows[slot] if slot in allrows else []) if id(x) not in grouped]
        out(f"SUM {slot}: " + " | ".join(f"{k} {line(v)}" for k, v in sorted(agg.items()))
            + (f" | ungrouped {line(rest)} cats {sorted({x['category'] for x in rest})}" if rest else ""))
    for g in sorted(by, key=lambda g: (g[0], -len(by[g]['w3']))):
        d = by[g]
        out(f"{g[0]:2} {g[1][:44]:44} | W3 {line(d['w3'])} | W7 {line(d['w7'])} | N1 {line(d['n1'])} | ALL {line(d['all'])}")
    out("-- page kind_health (created last 21 days) --")
    for k, st in sorted(kind_health(db, cfg).items(), key=lambda kv: -kv[1]["n"]):
        out(f"  {st['name'][:40]:40} n {st['n']:4} {st['avg_cents']:+5.1f}c z {st['z']:+4.1f} behind {st['behind']}")
    out("-- page kind_rows all-time won/n (props No, sports; excl smaller/eight) --")
    for r in db.q("""SELECT substr(ticker,1,instr(ticker,'-')-1) s, category c, side, COUNT(*) n, SUM(result='won') w,
                     SUM(pnl_dollars) p FROM picks WHERE result IN ('won','lost') AND COALESCE(tier,'') NOT IN ('smaller','eight')
                     AND category IN ('props','sports') GROUP BY 1,2,3 ORDER BY 4 DESC LIMIT 30"""):
        out(f"  {r['s']} {r['c']} {r['side']} won {r['w']} of {r['n']} at10 {r['p']:+.2f}")
    out("-- test tables --")
    for t in ("cut_practice", "safer_practice", "waiting_practice", "hourly_practice", "wx_practice", "sure5_practice",
              "pinnacle_practice", "poly_check", "ingame_snaps", "src_check", "longshot_trials", "tennis_trials",
              "tennis_gaps", "built_combos"):
        try:
            cols = [c["name"] for c in db.q(f"PRAGMA table_info({t})")]
            tc = next((c for c in cols if c.endswith("_at") or c in ("day", "market_date", "logged")), None)
            rc = "result" if "result" in cols else None
            q = f"SELECT COUNT(*) n" + (f", MIN({tc}) a, MAX({tc}) b" if tc else "") + \
                (f", SUM({rc} IS NOT NULL AND {rc}<>'') d" if rc else "") + f" FROM {t}"
            r = db.q(q)[0]
            out(f"  {t}: n {r['n']} first {r['a'] if tc else '-'} last {r['b'] if tc else '-'} done {r['d'] if rc else '-'} ({tc})")
        except Exception as e:
            out(f"  {t}: {type(e).__name__} {e}")
    out("##### END STUDY #####")
