"""Temporary study (Dec 16): open practice picks by kind vs what the Picks line counts. App picks only."""
from collections import Counter
from datetime import datetime, timezone


def run(db, cfg, out=print):
    from .learning import practice_reason
    from .closing import _eastern_date
    now = datetime.now(timezone.utc)
    today = _eastern_date(now.isoformat())
    rid = db.q("SELECT id FROM runs WHERE kind IN ('update','demo') ORDER BY id DESC LIMIT 1")[0]["id"]
    flagged = {(r["ticker"], r["side"]) for r in db.q("SELECT ticker, side FROM evaluations WHERE run_id=? AND flagged=1", (rid,))}
    rows = db.q("SELECT * FROM picks WHERE result IS NULL")
    out(f"STUDY now={now.isoformat(timespec='minutes')} today_et={today} run={rid} open_picks={len(rows)} flagged_now={len(flagged)}")
    c = Counter(); cf = Counter(); cd = Counter()
    for r in rows:
        why = practice_reason(r, cfg) or "ON BET NOW KIND"
        md = str(r["market_date"] or "")[:10]
        when = "today" if md == today else ("past" if md < today else "later")
        c[(why, when)] += 1
        if (r["ticker"], r["side"]) in flagged:
            cf[(why, when)] += 1
    for (why, when), n in sorted(c.items(), key=lambda kv: (kv[0][1], -kv[1])):
        out(f"STUDY open {when:5} {n:4} still_flagged={cf.get((why, when), 0):3}  {why}")
    made = Counter()
    for r in db.q("SELECT * FROM picks"):
        if _eastern_date(str(r["created_at"])) == today:
            made[practice_reason(r, cfg) or "ON BET NOW KIND"] += 1
    out(f"STUDY made_today total={sum(made.values())}")
    for k, n in made.most_common():
        out(f"STUDY made_today {n:4} {k}")
