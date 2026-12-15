"""TEMPORARY (Dec 15): why Bet now is thin tonight. App picks only, no account data."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import os, yaml
from . import digest, closing


def _reasons(p, cfg, weak, shown_at=None):
    r = []
    if digest.is_hidden(p, cfg):
        r.append("hidden kind")
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    try:
        if closing.coin_flip(p, cfg): r.append("40-60c No")
        if p["category"] == "sports" and closing.practice_series(p, po): r.append("game winners practice")
        if p["category"] in ("props", "sports") and closing.too_pricey(p, po): r.append("93c+")
        if p["category"] == "props" and closing.stale_odds(p, po): r.append("odds 3h+ old")
        if p["category"] == "props" and closing.before_game_day(p, po): r.append("NFL before game day")
        if p["category"] == "props" and closing.form_against(p, po): r.append("form against")
    except Exception as e:
        r.append(f"err {e}")
    if closing.practice_only(p, cfg, shown_at) and not r:
        r.append("No-prop series/morning rule")
    if weak and digest.is_weak(p, weak):
        r.append("behind lately")
    return r


def run_study(db, cfg, out):
    out("== Tonight check (Dec 15) ==")
    closing.use_db(db)
    old = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "_old_config.yaml")))
    g = digest.gather(db, cfg)
    if not g:
        out("no run"); return
    run = g["run"]
    out(f"latest run {run['id']} started {run['started_at']}")
    weak = digest.weak_kinds(g)
    out(f"behind-lately kinds: {sorted(weak)}")
    for lab, rows in (("this run flagged", g["picks"]), ("this run likely", g.get("likely") or []),
                      ("earlier today still listed", g.get("earlier") or [])):
        out(f"{lab}: {len(rows)}")
        for p in rows:
            s = str(p["ticker"]).split("-")[0]
            keys = p.keys()
            tier = p["tier"] if "tier" in keys else ""
            out(f"  {p['category']:7} {s:14} {p['side']:3} {round((p['price'] or 0)*100):3}c ev {p['ev_cents'] or 0:+.1f} "
                f"date {p['market_date']} tier {tier} now:{_reasons(p, cfg, weak) or 'BET NOW'} "
                f"old:{_reasons(p, old, weak) or 'BET NOW'}")

    out("Bet now candidates, latest run (times UTC):")
    starts = g.get("starts") or {}
    for p in list(g["picks"]) + list(g.get("likely") or []):
        if _reasons(p, cfg, weak):
            continue
        keys = p.keys()
        oa = p["odds_at"] if "odds_at" in keys else None
        by = digest.odds_deadline_ms(p, cfg)
        st = closing.game_start(p["ticker"])
        out(f"  {str(p['ticker']).split('-')[0]} {p['side']} {round((p['price'] or 0)*100)}c odds_at {oa} "
            f"leaves {datetime.fromtimestamp(by/1000, timezone.utc).isoformat() if by else None} start {st}")
    # Whole day: everything flagged in runs since 6 AM ET
    since = "2026-12-15T11:00"
    rows = db.q("""SELECT e.*, p.created_at AS logged_at, p.tier AS tier FROM evaluations e
                   JOIN runs r ON r.id=e.run_id JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                   WHERE r.started_at>=? AND e.flagged IN (1,2)""", (since,))
    seen = {}
    for p in rows:
        seen.setdefault((p["ticker"], p["side"]), p)
    out(f"distinct picks flagged since 6 AM ET: {len(seen)}")
    cnow, cold = Counter(), Counter()
    for p in seen.values():
        s = str(p["ticker"]).split("-")[0]
        k = f"{p['category']}|{s}|{p['side']}"
        rn = _reasons(p, cfg, weak, p["logged_at"]); ro = _reasons(p, old, weak, p["logged_at"])
        cnow[(k, "BET NOW" if not rn else ",".join(rn))] += 1
        cold[(k, "BET NOW" if not ro else ",".join(ro))] += 1
    out("by kind, today's rules:")
    for (k, r), n in sorted(cnow.items()):
        out(f"  {n:3} {k:28} {r}")
    out("by kind, rules before 3 PM:")
    for (k, r), n in sorted(cold.items()):
        out(f"  {n:3} {k:28} {r}")
    out(f"total Bet now today's rules: {sum(n for (k, r), n in cnow.items() if r == 'BET NOW')}; "
        f"before 3 PM rules: {sum(n for (k, r), n in cold.items() if r == 'BET NOW')}")
    # Evaluations this run: how close things came
    rid = run["id"]
    for c in ("sports", "props", "combo"):
        r = db.q("""SELECT COUNT(*) n, SUM(ev_cents>0) pos, MAX(ev_cents) mx FROM evaluations
                    WHERE run_id=? AND category=?""", (rid, c))[0]
        out(f"run {c}: {r['n']} priced, {r['pos']} with any edge, best {r['mx']}")
    # Tonight's slate
    now = datetime.now(timezone.utc)
    st = db.q("SELECT ticker, start FROM market_starts")
    ev = Counter()
    for r in st:
        try:
            t = datetime.fromisoformat(str(r["start"]).replace("Z", "+00:00"))
        except Exception:
            continue
        if t.tzinfo is None: t = t.replace(tzinfo=timezone.utc)
        if now - timedelta(hours=3) <= t <= now + timedelta(hours=8):
            ev[(r["ticker"].split("-")[0], "-".join(r["ticker"].split("-")[:2]))] += 1
    per = Counter(s for s, e in ev)
    out(f"games starting -3h..+8h by series: {dict(per)}")
    # Recent days for comparison: distinct flagged picks per ET day that were Bet now today's rules
    for d in ("2026-12-12", "2026-12-13", "2026-12-14", "2026-12-15"):
        a = f"{d}T11:00"; b = (datetime.fromisoformat(d) + timedelta(days=1)).strftime("%Y-%m-%d") + "T07:00"
        rr = db.q("""SELECT e.*, p.created_at AS logged_at, p.tier AS tier FROM evaluations e
                     JOIN runs r ON r.id=e.run_id JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                     WHERE r.started_at>=? AND r.started_at<? AND e.flagged=1""", (a, b))
        dd = {}
        for p in rr:
            dd.setdefault((p["ticker"], p["side"]), p)
        nn = sum(1 for p in dd.values() if not _reasons(p, cfg, weak, p["logged_at"]))
        no = sum(1 for p in dd.values() if not _reasons(p, old, weak, p["logged_at"]))
        out(f"day {d} (6 AM to 2 AM): {len(dd)} flagged, Bet now today's rules {nn}, old rules {no}")
