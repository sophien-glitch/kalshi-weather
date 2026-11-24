"""Smaller bets: on a thin day, the best 2 or 3 bets that are still ahead after the fee.

A normal pick needs a cushion (5c or more expected per contract). Some days nothing
clears it, and the page shows nothing at all. These fill the day up to a few bets
from what the app already checked this run: still ahead of Kalshi's price after the
fee, but by less. They're marked "Smaller bet" on the page and tracked on their own
in "Is the app working?", so their record shows whether they're worth it.

Only kinds that are on show count (No player props and single games; Yes props,
weather and combos stay out). One per player per game, one per game for games.
The app only reads: nothing here places or changes a bet.
"""
from datetime import timedelta

from .flag import pct
from .props import player_key
from .sports import schedule_day

SHOWN = ("props", "sports")


def _who(row):
    """The thing a pick is really about: one player in one game, or one game."""
    if row["category"] == "props":
        return ("props",) + player_key(row["ticker"])
    return ("sports", row["event_ticker"])


def reason(prob, price, fee, ev_c):
    return (f"Smaller bet. The app gives this {pct(prob)} to win; Kalshi sells it at {price * 100:.0f}¢. "
            f"After the {fee * 100:.1f}¢ fee that's about {ev_c:.1f}¢ expected per contract. That's less "
            "than a full pick needs, so it's only here because the day is thin. Keep it small.")


def top_up(up, run_id, hidden=()):
    """Marks this run's best near-miss bets as smaller-bet picks until each day (today
    and tomorrow, Eastern) has `aim` picks on show. Returns counts for the run notes."""
    pc = up.cfg["picks"]
    sc = pc.get("smaller") or {}
    out = {"added": 0}
    if not sc.get("enabled", True):
        return out
    aim = int(sc.get("aim", 3))
    min_ev = float(sc.get("min_ev_cents", 1))
    min_prob = float(sc.get("min_prob", 0.5))
    lo = float(pc.get("min_price_cents", 10)) / 100
    hi = float(sc.get("max_price_cents", 95)) / 100
    top_prob = float((pc.get("likely") or {}).get("max_trusted_prob", 0.97))
    need_size = int(pc.get("min_contracts_available", 20))
    hidden = set(hidden)

    def on_show(r):
        kind = f"props-{r['side']}" if r["category"] == "props" else r["category"]
        return kind not in hidden and r["category"] not in hidden

    # Who already has a pick (any run, any tier): those stay one bet each.
    taken, smaller_before = set(), set()
    for r in up.db.q("SELECT ticker, side, event_ticker, category, tier FROM picks WHERE category IN (?,?)", SHOWN):
        if r["tier"] == "smaller":
            smaller_before.add((r["ticker"], r["side"]))
        else:
            taken.add(_who(r))

    today = schedule_day(up.now)
    for d in (today, today + timedelta(days=1)):
        ds = d.isoformat()
        shown = [r for r in up.db.q("""SELECT * FROM evaluations WHERE run_id=? AND market_date=?
                                        AND flagged IN (1,2)""", (run_id, ds)) if on_show(r)]
        used = {_who(r) for r in shown} | taken
        room = aim - len(shown)
        if room <= 0:
            continue
        cands = up.db.q(f"""SELECT * FROM evaluations WHERE run_id=? AND market_date=? AND flagged=0
                            AND category IN ({','.join('?' * len(SHOWN))})
                            AND skip_reason LIKE 'expected gain%'
                            AND ev_cents>=? AND prob>=? AND prob>price AND price>=? AND price<=?
                            AND contracts_available>=?
                            ORDER BY ev_cents DESC, prob DESC""",
                        (run_id, ds, *SHOWN, min_ev, min_prob, lo, hi, need_size))
        for r in cands:
            if room <= 0:
                break
            if not on_show(r) or min(r["prob"], top_prob) - r["price"] - r["fee"] <= 0:
                continue
            who = _who(r)
            if who in used:
                continue
            used.add(who)
            room -= 1
            why = reason(r["prob"], r["price"], r["fee"], r["ev_cents"])
            up.db.x("""UPDATE evaluations SET flagged=1, skip_reason=NULL, reason=?
                       WHERE run_id=? AND ticker=? AND side=?""", (why, run_id, r["ticker"], r["side"]))
            up.db.x("""INSERT OR IGNORE INTO picks
                (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                 market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                 stake, model_version, reason, tier)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (up.now_iso, up.now_iso, run_id, r["category"], r["city"], r["ticker"], r["event_ticker"],
                 ds, r["label"], r["side"], r["prob"], r["price"], r["fee"], r["ev_cents"],
                 r["contracts_available"], int(pc["paper_stake"]), r["model_version"], why, "smaller"))
            up.db.x("UPDATE picks SET last_flagged_at=? WHERE ticker=? AND side=?",
                    (up.now_iso, r["ticker"], r["side"]))
            out["added"] += 1
            k = "again" if (r["ticker"], r["side"]) in smaller_before else "new"
            out[k] = out.get(k, 0) + 1
    return out
