"""How a pick counts (Dec 20, her "Build all four").

Her rule: a pick the app showed on Bet now is an app pick, even if it drops off later. Every pick
counts once. Until Dec 20 a pick counted where it was first logged, at that price: one first
logged as practice only (an NFL prop the day before kickoff, an NBA prop on sportsbook odds over 3
hours old, a No at 40 to 60¢, latest games against it) stayed a practice pick even when it showed
on Bet now later. Now such a pick counts as a Bet now pick from the first time it shows on Bet now,
at Kalshi's price then. Its first practice price and time are kept in practice_price/practice_at.

promote() runs each update, before the page is built. The first time it runs it also looks back
over every pick since Nov 20 (108 finished picks moved on Dec 20).
"""
from datetime import datetime, timezone

META = "CREATE TABLE IF NOT EXISTS counting_meta (key TEXT PRIMARY KEY, value TEXT)"
BACKFILL_KEY = "backfill_dec20"
SINCE = "2026-11-20"


def _cols(db):
    have = {r["name"] for r in db.q("PRAGMA table_info(picks)")}
    for c, t in (("practice_price", "REAL"), ("practice_at", "TEXT"), ("betnow_at", "TEXT")):
        if c not in have:
            db.x(f"ALTER TABLE picks ADD COLUMN {c} {t}")


def _t(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def on_bet_now_at(row, e, cfg):
    """True when this practice pick, priced as evaluation e, would show on Bet now. Rules that go
    by when the pick was first shown (NBA No props 12+ hours before tip-off) still use its first
    time; rules that go by the moment (old odds, game day, price ranges) use e's."""
    from .learning import practice_reason
    chk = dict(row)
    chk.update(price=e["price"], fee=e["fee"], odds_at=e["odds_at"], evaluated_at=e["evaluated_at"],
               logged_at=row["created_at"], prob=e["prob"], ev_cents=e["ev_cents"])
    return practice_reason(chk, cfg) is None


def _pnl(row, price, cfg):
    from .settle import pick_pnl
    if row["result"] not in ("won", "lost"):
        return row["pnl_dollars"]
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    res = row["side"] if row["result"] == "won" else ("no" if row["side"] == "yes" else "yes")
    return round(pick_pnl(row["side"], price, int(row["stake"] or 1), res, rate)[1], 2)


def promote(db, cfg, now=None):
    """Moves practice picks that have shown on Bet now to count from that moment. Returns how many
    moved this time (a count of the app's own practice picks, never her bets)."""
    from .learning import practice_reason
    now = now or datetime.now(timezone.utc)
    db.x(META)
    _cols(db)
    done = db.q("SELECT value FROM counting_meta WHERE key=?", (BACKFILL_KEY,))
    if done:
        last = db.q("SELECT MAX(run_id) AS r FROM evaluations")[0]["r"]
        where, args = "result IS NULL", ()
        ev_where, ev_args = "AND run_id=?", (last,)
    else:
        where, args = "market_date >= ?", (SINCE,)
        ev_where, ev_args = "", ()
    rows = [dict(r) for r in db.q(f"SELECT * FROM picks WHERE betnow_at IS NULL AND price IS NOT NULL AND {where}", args)]
    rows = [r for r in rows if practice_reason(r, cfg)]
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    by = {}
    tks = sorted({r["ticker"] for r in rows})
    for i in range(0, len(tks), 400):
        ch = tks[i:i + 400]
        for e in db.q(f"""SELECT ticker, side, evaluated_at, odds_at, price, fee, prob, ev_cents FROM evaluations
                          WHERE flagged=1 AND price > 0 AND ticker IN ({','.join('?' * len(ch))}) {ev_where}
                          ORDER BY evaluated_at""", tuple(ch) + ev_args):
            by.setdefault((e["ticker"], e["side"]), []).append(dict(e))
    moved = 0
    for r in rows:
        st = starts.get(r["ticker"])
        for e in by.get((r["ticker"], r["side"]), []):
            if e["evaluated_at"] < (r["created_at"] or ""):
                continue
            if st and _t(e["evaluated_at"]) >= _t(st):
                break
            if on_bet_now_at(r, e, cfg):
                db.x("""UPDATE picks SET practice_price=price, practice_at=created_at, betnow_at=?, created_at=?,
                        price=?, fee=?, odds_at=?, prob=?, ev_cents=?, pnl_dollars=? WHERE id=?""",
                     (e["evaluated_at"], e["evaluated_at"], e["price"], e["fee"], e["odds_at"], e["prob"],
                      e["ev_cents"], _pnl(r, e["price"], cfg), r["id"]))
                moved += 1
                break
    moved += _promote_watch(db, cfg, starts)
    if not done:
        db.x("INSERT OR REPLACE INTO counting_meta (key, value) VALUES (?, ?)",
             (BACKFILL_KEY, now.isoformat(timespec="seconds")))
    db.commit()
    return moved


THIN = "Thin-day pick."


def _promote_watch(db, cfg, starts):
    """Dec 28 evening (her yes, as its own change): a Watchlist / Practice pick (a small pick saved
    with the frozen rule-set tag) that later clears the full bar becomes a regular pick (record()
    sets its tier to edge), so practice_reason() no longer names it and promote() skipped it: it
    kept counting at its first small-pick price. Here it counts from the first update that showed
    it on Bet now, at Kalshi's price then, like every other practice pick since Dec 20. Only tagged
    picks (saved since 1:45 PM ET Dec 28) can match. The rule-set tag and the buy now vs post 2c
    lower test are left as they are: the test enrolls from the update's own prices before this runs
    and never reads picks' price. Each pick moves once (betnow_at), finished or not."""
    from . import betnow
    if not betnow.strict(cfg):
        return 0
    cats = ("props", "sports")
    rows = [dict(r) for r in db.q(f"""SELECT * FROM picks WHERE betnow_at IS NULL AND price IS NOT NULL
                                      AND rule_set IS NOT NULL AND tier IN ('edge','eight')
                                      AND reason LIKE ? AND category IN ({','.join('?' * len(cats))})""",
                                  (THIN + "%", *cats))]
    moved = 0
    for r in rows:
        evs = db.q("""SELECT ticker, side, evaluated_at, odds_at, price, fee, prob, ev_cents, reason FROM evaluations
                      WHERE ticker=? AND side=? AND flagged=1 AND price > 0 AND evaluated_at >= ?
                      AND (reason IS NULL OR reason NOT LIKE ?) ORDER BY evaluated_at""",
                   (r["ticker"], r["side"], r["created_at"] or "", THIN + "%"))
        st = starts.get(r["ticker"])
        for e in evs:
            if st and _t(e["evaluated_at"]) >= _t(st):
                break
            if on_bet_now_at(r, e, cfg):
                db.x("""UPDATE picks SET practice_price=price, practice_at=created_at, betnow_at=?, created_at=?,
                        price=?, fee=?, odds_at=?, prob=?, ev_cents=?, pnl_dollars=? WHERE id=?""",
                     (e["evaluated_at"], e["evaluated_at"], e["price"], e["fee"], e["odds_at"], e["prob"],
                      e["ev_cents"], _pnl(r, e["price"], cfg), r["id"]))
                moved += 1
                break
    return moved

