"""Temporary study (Dec 15, branch only): last night's practice-only picks by kind, and each
kind's running total since Nov 20, at 1 share after Kalshi's fee. App picks only, never her account."""
from .closing import coin_flip, too_pricey, before_game_day, form_against, first_shown, game_start, _when


def kind(r, cfg):
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    s = str(r["ticker"]).split("-")[0]
    if r["category"] == "weather":
        return "Weather"
    if r["category"] not in ("props", "sports"):
        return None
    try:
        if too_pricey(r, po):
            return "93c+ after fee"
    except Exception:
        pass
    try:
        if coin_flip(r, cfg):
            return "No props 40-60c"
    except Exception:
        pass
    if r["category"] == "props" and r["side"] == "no":
        if s == "KXNBAREB":
            return "NBA rebounds No"
        if s == "KXNBAAST":
            return "NBA assists No"
        if s == "KXNFLREC" and (r["price"] or 0) >= 0.70 - 1e-9:
            return "NFL catches No 70c+"
        if s.startswith("KXNBA"):
            try:
                st, seen = game_start(r["ticker"]), _when(first_shown(r))
                if st and seen and (st - seen).total_seconds() / 3600 >= 12:
                    return "NBA No props 12h+ early"
            except Exception:
                pass
    if r["category"] == "props":
        try:
            if before_game_day(r, po):
                return "NFL props before game day"
        except Exception:
            pass
        try:
            if form_against(r, po):
                return "Recent games disagree"
        except Exception:
            pass
    return None


def run_study(db, cfg, out=print):
    out("##### STUDY practice kinds by night (branch only) #####")
    rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND created_at >= '2026-11-20'""")
    agg = {}
    for r in rows:
        k = kind(r, cfg)
        if not k:
            continue
        cost = (r["price"] or 0) + (r["fee"] or 0)
        pn = (1 - cost) if r["result"] == "won" else -cost
        md = str(r["market_date"] or "")
        for slot in ("all", "dec14" if md == "2026-12-14" else None, "dec7up" if md >= "2026-12-07" else None):
            if not slot:
                continue
            d = agg.setdefault((k, slot), [0, 0, 0.0, 0.0])
            d[0] += 1; d[1] += r["result"] == "won"; d[2] += pn; d[3] += r["price"] or 0
    for k in sorted({k for k, _ in agg}):
        line = [f"  {k:28}"]
        for slot in ("dec14", "dec7up", "all"):
            n, w, p, pr = agg.get((k, slot), [0, 0, 0.0, 0.0])
            line.append(f"{slot} n {n:4} won {w:4} price {pr / max(n, 1):.0%} ${p:+6.2f} {p / max(n, 1) * 100:+5.1f}c")
        out(" | ".join(line))
    out("##### END STUDY #####")
