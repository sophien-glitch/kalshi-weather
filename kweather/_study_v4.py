"""Temporary check (Dec 15, branch only): the new Record numbers on the live database. App
practice picks only, never her account. 1 share after Kalshi's fee."""
from datetime import datetime, timezone

from .learning import kind_health, practice_summary


def _s(st):
    return f"{st['won']}/{st['n']} {st['avg_cents']:+.1f}c {st['pnl']:+.2f}"


def run_study(db, cfg, out):
    out("=== Dec 15 build check (app practice picks only) ===")
    kh = kind_health(db, cfg)
    for k, st in sorted(kh.items(), key=lambda kv: (not kv[1]["live"], -kv[1]["n"])):
        ko = st.get("kept_off")
        out(f"  kind {st['name']:34} live={int(st['live'])} {_s(st)} label={st['label']}"
            + (f" | kept off {ko['n']} {ko['avg_cents']:+.1f}c" if ko and ko.get("n") else ""))
    out(f"  live kinds total {sum(st['n'] for st in kh.values() if st['live'])}")
    out("  ahead (more than 1 share): " + ", ".join(sorted(st["name"] for st in kh.values()
                                                         if st["live"] and st["label"] == "Ahead")))
    ps = practice_summary(db, cfg)
    out(f"  summary {ps['from']} to {ps['to']}: live {_s(ps['live'])}; practice {_s(ps['practice'])}; "
        f"all {_s(ps['all'])}; ever since {ps['ever_from']} {_s(ps['ever'])}")
    for k, st in sorted(ps["groups"].items(), key=lambda kv: -kv[1]["n"]):
        out(f"  group {k:46} {_s(st)} {st['label']}")
    out(f"  lately: last day {ps['last_day']}, week from {ps['week_from']}")
    for k, v in sorted(ps["lately"].items(), key=lambda kv: -kv[1]["week"]["n"]):
        out(f"    {k:46} last {v['last']['won']}/{v['last']['n']} {v['last']['pnl']:+.2f} · "
            f"week {v['week']['won']}/{v['week']['n']} {v['week']['pnl']:+.2f}")
    from .digest import _waiting_now, _waiting_over
    from datetime import date
    rows = db.q("""SELECT p.*, m.yes_bid AS m_yes_bid, m.no_bid AS m_no_bid, m.yes_ask AS m_yes_ask,
                   m.no_ask AS m_no_ask, m.settles_at, m.result AS m_result
                   FROM picks p LEFT JOIN pick_marks m ON m.ticker = p.ticker WHERE p.result IS NULL""")
    today = datetime.now(timezone.utc).astimezone().date()
    over = unp = ah = bh = 0
    tot = 0.0
    for p in rows:
        if _waiting_over(p, today):
            over += 1
            continue
        g, now = _waiting_now(p, cfg)
        if g is None:
            unp += 1
            continue
        tot += g
        ah += g >= 0
        bh += g < 0
    out(f"  waiting {len(rows)}: over {over}, no price {unp}, ahead {ah}, behind {bh}, total {tot:+.2f} at 1 share")
