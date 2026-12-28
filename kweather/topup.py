"""Smaller bets: on a thin day, the best 2 or 3 bets that are still ahead after the fee.

A normal pick needs a cushion (5c or more expected a share). Some days nothing
clears it, and the page shows nothing at all. These fill the day up to a few bets
from what the app already checked this run: still ahead of Kalshi's price after the
fee, but by less. They're marked "Thin-day pick" on the page. Dec 17 (her yes): their
record counts under their own kind (NBA threes No...), like every other pick.

Bets expected to make 8c or more (regular_from_cents) show as regular picks on any
day, however many there are, and count under their own kind too.

Only kinds that are on show count (No player props and single games; Yes props,
weather and combos stay out). One per player per game, one per game for games.
The app only reads: nothing here places or changes a bet.
"""
from datetime import timedelta

from .closing import paused_types, practice_only
from .betnow import rule_set
from .flag import pct
from .props import player_key
from .sports import SECOND_SCHEMA, schedule_day

SHOWN = ("props", "sports")


def _who(row):
    """The thing a pick is really about: one player in one game, or one game."""
    if row["category"] == "props":
        return ("props",) + player_key(row["ticker"])
    return ("sports", row["event_ticker"])


def reason_eight(prob, price, fee, ev_c, bar):
    return (f"The app gives this {pct(prob)} to win; Kalshi sells it at {price * 100:.0f}¢. After the "
            f"{fee * 100:.1f}¢ fee that's about {ev_c:.1f}¢ expected a share, which clears the "
            f"{bar:g}¢ bar for a regular pick.")


def reason(prob, price, fee, ev_c):
    # Dec 16 (her ask: what is a "full pick"?): plain words, and no share advice on the card.
    return (f"Thin-day pick. The app gives this {pct(prob)} to win; Kalshi sells it at {price * 100:.0f}¢. "
            f"After the {fee * 100:.1f}¢ fee that's about {ev_c:.1f}¢ expected a share. That's under what "
            "a regular pick needs, so it's only here because the day is thin.")


def top_up(up, run_id, hidden=()):
    """Two passes over this run's near misses for today and tomorrow (Eastern):
    every bet expected to make `regular_from_cents` or more becomes a regular pick
    (tier 'eight', counted under its own kind), then smaller bets fill the day up to
    `aim` picks on show. Returns counts for the run notes."""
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
    regular_from = float(sc.get("regular_from_cents", 8))
    out["regular"] = 0
    hidden = set(hidden)
    try:
        paused = paused_types(up.db, up.cfg, up.now_iso)
    except Exception:
        paused = {}
    out["paused"] = 0

    def on_show(r):
        kind = f"props-{r['side']}" if r["category"] == "props" else r["category"]
        return kind not in hidden and r["category"] not in hidden

    # Who already has a pick (any run, any tier): one bet each. The same pick again
    # is fine (it keeps it current); another line on the same player isn't.
    # Practice-only picks (closing.practice_only) don't claim the player: they're kept off
    # Bet now, so another line on the same player can still go there.
    owned, smaller_before, first = {}, set(), {}
    for r in up.db.q("""SELECT ticker, side, event_ticker, category, tier, created_at, price, odds_at FROM picks
                        WHERE category IN (?,?)""", SHOWN):
        first[(r["ticker"], r["side"])] = r["created_at"]
        if r["tier"] in ("smaller", "eight"):
            smaller_before.add((r["ticker"], r["side"]))
        if not practice_only(r, up.cfg, r["created_at"]):
            owned.setdefault(_who(r), set()).add((r["ticker"], r["side"]))

    def off(r):
        return practice_only(r, up.cfg, first.get((r["ticker"], r["side"])) or up.now_iso)

    def free(r, used):
        who = _who(r)
        if who in used or (off(r) and ("off",) + who in used):
            return False
        return (r["ticker"], r["side"]) in owned.get(who, {(r["ticker"], r["side"])})

    def claim(r, used):
        used.add(("off",) + _who(r) if off(r) else _who(r))

    # NHL back-to-backs and ESPN's college prediction: a game that needed more edge
    # needs it here too, and keeps its note.
    up.db.x(SECOND_SCHEMA)
    second = {r["ticker"]: (r["extra_cents"] or 0, r["note"] or "")
              for r in up.db.q("SELECT * FROM second_opinions WHERE run_id=?", (run_id,))}

    def adj(r):
        return r["ev_cents"] - second.get(r["ticker"], (0, ""))[0]

    def with_note(r, why):
        note = second.get(r["ticker"], (0, ""))[1]
        return f"{why} {note}" if note else why

    today = schedule_day(up.now)
    for d in (today, today + timedelta(days=1)):
        ds = d.isoformat()
        shown = [r for r in up.db.q("""SELECT * FROM evaluations WHERE run_id=? AND market_date=?
                                        AND flagged IN (1,2)""", (run_id, ds)) if on_show(r)]
        used = set()
        for r in shown:
            claim(r, used)
        # Practice-only No props (closing.practice_only: coin flips, NBA mornings, paused series)
        # are kept off Bet now, so they leave room.
        room = aim - sum(1 for r in shown if not off(r))
        cands = up.db.q(f"""SELECT * FROM evaluations WHERE run_id=? AND market_date=? AND flagged=0
                            AND category IN ({','.join('?' * len(SHOWN))})
                            AND skip_reason LIKE 'expected gain%'
                            AND ev_cents>=? AND prob>=? AND prob>price AND price>=? AND price<=?
                            AND contracts_available>=?
                            ORDER BY ev_cents DESC, prob DESC""",
                        (run_id, ds, *SHOWN, min_ev, min_prob, lo, hi, need_size))
        def mark(r, tier, why):
            up.db.x("""UPDATE evaluations SET flagged=1, skip_reason=NULL, reason=?
                       WHERE run_id=? AND ticker=? AND side=?""", (why, run_id, r["ticker"], r["side"]))
            up.db.x("""INSERT OR IGNORE INTO picks
                (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                 market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                 stake, model_version, reason, tier, odds_at, rule_set)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (up.now_iso, up.now_iso, run_id, r["category"], r["city"], r["ticker"], r["event_ticker"],
                 ds, r["label"], r["side"], r["prob"], r["price"], r["fee"], r["ev_cents"],
                 r["contracts_available"], int(pc["paper_stake"]), r["model_version"], why, tier,
                 r["odds_at"] if "odds_at" in r.keys() else None, rule_set(up.cfg)))
            up.db.x("UPDATE picks SET last_flagged_at=? WHERE ticker=? AND side=?",
                    (up.now_iso, r["ticker"], r["side"]))
            if tier == "eight":   # a smaller bet that now clears 8c shows as a regular pick
                up.db.x("UPDATE picks SET tier='eight' WHERE ticker=? AND side=? AND tier IN ('smaller','paused')",
                        (r["ticker"], r["side"]))
            k = "again" if (r["ticker"], r["side"]) in smaller_before else "new"
            out[k] = out.get(k, 0) + 1

        from .closing import practice_stopped
        ok = [r for r in cands
              if on_show(r) and min(r["prob"], top_prob) - r["price"] - r["fee"] > 0 and adj(r) >= min_ev
              # Dec 24 (her yes): practice kinds she stopped log no new picks.
              and not (practice_stopped(dict(r), up.cfg, up.now_iso)
                       and not up.db.q("SELECT 1 FROM picks WHERE ticker=? AND side=?", (r["ticker"], r["side"])))]
        # Pass 1: everything expected to make 8c or more is a regular pick, however many.
        for r in ok:
            if adj(r) < regular_from or not free(r, used):
                continue
            claim(r, used)
            room -= 0 if off(r) else 1
            mark(r, "eight", with_note(r, reason_eight(r["prob"], r["price"], r["fee"], r["ev_cents"],
                                                        regular_from)))
            out["regular"] += 1
        # Pass 2: smaller bets fill what's left of the day. Practice-only ones don't take a
        # place on Bet now; they get their own allowance of `aim` so practice doesn't balloon.
        off_room = aim
        for r in ok:
            if room <= 0 and off_room <= 0:
                break
            if (off_room if off(r) else room) <= 0 or not free(r, used):
                continue
            if off(r):
                off_room -= 1
            claim(r, used)
            if r["category"] == "props" and (r["ticker"].split("-")[0], r["side"]) in paused:
                # Kept off the page but still logged and graded, so the type can come back.
                up.db.x("""UPDATE evaluations SET skip_reason='paused: this kind of smaller bet is behind'
                           WHERE run_id=? AND ticker=? AND side=?""", (run_id, r["ticker"], r["side"]))
                up.db.x("""INSERT OR IGNORE INTO picks
                    (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                     market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                     stake, model_version, reason, tier, rule_set)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (up.now_iso, up.now_iso, run_id, r["category"], r["city"], r["ticker"], r["event_ticker"],
                     ds, r["label"], r["side"], r["prob"], r["price"], r["fee"], r["ev_cents"],
                     r["contracts_available"], int(pc["paper_stake"]), r["model_version"],
                     "Paused thin-day pick (practice only).", "paused", rule_set(up.cfg)))
                out["paused"] += 1
                continue
            room -= 0 if off(r) else 1   # logged as practice, kept off Bet now
            mark(r, "smaller", with_note(r, reason(r["prob"], r["price"], r["fee"], r["ev_cents"])))
            out["added"] += 1
    return out
