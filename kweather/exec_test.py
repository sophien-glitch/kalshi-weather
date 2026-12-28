"""Dec 28 (her 4-part plan, typed yes Dec 28): the one execution test, buy now vs post 2c lower.

Each pick tagged with the frozen rule set (picks.rule_set) is enrolled once, the first time it
shows on Bet now: the app's chance and Kalshi's ask at that moment are copied into exec_test and
never read again from picks (the promote step rewrites picks). Two practice 1-share orders:
- Way 1, buy now: Kalshi's ask, with the buy-now (taker) fee.
- Way 2, post 2c lower: ask minus exec_test.post_under_cents, with the fee Kalshi charges a posted
  order in that series (none for player props), cancelled at the listed start.
After the game settles, each row's result columns are filled once, in one UPDATE that only touches
rows not graded yet. Way 2 counts as filled only when a trade went at least 1c past the posted
price with the buyer on the other side ("through", a sure fill); "touched" (any trade at the posted
price or better) is kept beside it as the upper bound. Practice only: nothing is placed.
"""
from datetime import datetime, timezone

from .fees import fee_per_contract
from .waiting_practice import FEES_SCHEMA, _ts, market_trades, series_of, wait_fee, would_fill

CATS = ("props", "sports", "combo")
RESULT_COLS = ("graded_at", "trades_seen", "way2_touched", "way2_through", "result", "way1_pnl", "way2_pnl")
ENROLL_COLS = ("rule_set", "enrolled_at", "ticker", "side", "category", "kind", "prob", "read_at", "ask",
               "ask_fee", "post_price", "post_fee", "fee_type", "start_at")
NAME = "Buy now vs post 2¢ lower"


def settings(cfg):
    return ((cfg or {}).get("exec_test")) or {}


def _fee_type(db, ticker):
    try:
        db.x(FEES_SCHEMA)
        r = db.q("SELECT fee_type, fee_multiplier FROM series_fees WHERE series=?", (series_of(ticker),))
    except Exception:
        return None, None
    return (r[0]["fee_type"], r[0]["fee_multiplier"]) if r else (None, None)


def _save_fee_type(db, kalshi, ticker, now_iso):
    """Reads the series' fee type from Kalshi once, so the posted order's fee is known at enrollment."""
    ft, mult = _fee_type(db, ticker)
    if ft is not None or kalshi is None:
        return ft, mult
    try:
        d = kalshi.series(series_of(ticker)) or {}
    except Exception:
        return None, None
    db.x("INSERT OR REPLACE INTO series_fees VALUES (?,?,?,?)",
         (series_of(ticker), d.get("fee_type"), d.get("fee_multiplier"), now_iso))
    return d.get("fee_type"), d.get("fee_multiplier")


def enroll(up, run_id):
    """Enrolls tagged picks that show on Bet now in this run and aren't in the test yet. Returns how many."""
    from . import betnow
    from .learning import practice_reason, kind_name, health_kind
    ec = settings(up.cfg)
    rs = betnow.rule_set(up.cfg)
    if not ec.get("enabled") or not rs:
        return 0
    under = int(ec.get("post_under_cents", 2)) / 100
    rows = up.db.q(f"""SELECT p.*, e.price AS e_price, e.prob AS e_prob, e.fee AS e_fee, e.odds_at AS e_odds,
                       e.ev_cents AS e_ev
                       FROM picks p JOIN evaluations e ON e.run_id=? AND e.ticker=p.ticker AND e.side=p.side
                       LEFT JOIN exec_test x ON x.rule_set=p.rule_set AND x.ticker=p.ticker AND x.side=p.side
                       WHERE p.rule_set=? AND p.result IS NULL AND x.id IS NULL AND e.flagged>0
                       AND p.category IN ({','.join('?' * len(CATS))})""", (run_id, rs, *CATS))
    n = 0
    for r in rows:
        chk = dict(r)
        chk.update(price=r["e_price"], prob=r["e_prob"], fee=r["e_fee"], odds_at=r["e_odds"], ev_cents=r["e_ev"],
                   logged_at=r["created_at"])
        try:
            if practice_reason(chk, up.cfg) is not None:
                continue   # not on Bet now (practice only, a small pick, or under the bar)
        except Exception:
            continue
        ask = float(r["e_price"])
        if not (0 < ask < 1):
            continue
        post = round(ask - under, 2)
        if post <= 0:
            continue
        ft, mult = _save_fee_type(up.db, up.kalshi, r["ticker"], up.now_iso)
        start = None
        try:
            s = up.db.q("SELECT start FROM market_starts WHERE ticker=?", (r["ticker"],))
            start = s[0]["start"] if s else None
        except Exception:
            start = None
        try:
            kind = kind_name(health_kind(r))
        except Exception:
            kind = None
        up.db.x("""INSERT OR IGNORE INTO exec_test (rule_set, enrolled_at, ticker, side, category, kind, prob,
                   read_at, ask, ask_fee, post_price, post_fee, fee_type, start_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rs, up.now_iso, r["ticker"], r["side"], r["category"], kind,
                 round(min(float(r["e_prob"]), betnow.top_prob(up.cfg)), 4), r["e_odds"], ask,
                 fee_per_contract(ask, 1), post, wait_fee(post, ft, mult) if ft else fee_per_contract(post, 1),
                 ft, start))
        n += 1
    return n


def money(result, price, fee):
    """Dollars for 1 share after the fee."""
    if result == "won":
        return round(1 - price - fee, 4)
    if result == "lost":
        return round(-(price + fee), 4)
    return 0.0


def grade(up, limit=60):
    """Fills the result columns, once, for enrolled picks whose game has started and that have settled."""
    if not settings(up.cfg).get("enabled"):
        return 0
    rows = up.db.q("""SELECT x.*, p.result AS p_result FROM exec_test x
                      JOIN picks p ON p.ticker=x.ticker AND p.side=x.side
                      WHERE x.graded_at IS NULL AND p.result IS NOT NULL ORDER BY x.id LIMIT ?""", (limit,))
    n = 0
    for r in rows:
        res = r["p_result"] if r["p_result"] in ("won", "lost") else "void"
        trades, touched, through = [], False, False
        try:
            shown = _ts(r["enrolled_at"])
            start = _ts(r["start_at"]) if r["start_at"] else None
        except (TypeError, ValueError):
            shown, start = None, None
        if res != "void" and shown and start and start > shown:
            try:
                trades = market_trades(up.kalshi, r["ticker"], shown.timestamp(), start.timestamp())
            except Exception:
                continue   # Kalshi's trade list unavailable: try again next run
            touched, through = would_fill(trades, r["side"], r["post_price"])
        w1 = money(res, r["ask"], r["ask_fee"])
        w2 = money(res, r["post_price"], r["post_fee"]) if through else 0.0
        up.db.x("""UPDATE exec_test SET graded_at=?, trades_seen=?, way2_touched=?, way2_through=?, result=?,
                   way1_pnl=?, way2_pnl=? WHERE id=? AND graded_at IS NULL""",
                (up.now_iso, len(trades), int(touched), int(through), res, w1, w2, r["id"]))
        n += 1
    return n


def summary(db, cfg=None):
    """Record's row: picks in the test, each way after fees, how many posted orders filled, and the
    winners a posted order would have missed. Void picks are left out of both ways."""
    try:
        rows = db.q("SELECT * FROM exec_test")
    except Exception:
        rows = []
    out = {"enrolled": len(rows), "open": 0, "n": 0, "way1": 0.0, "way2": 0.0, "filled": 0, "touched": 0,
           "missed": 0, "won": 0, "kinds": {}, "verdict": str(settings(cfg).get("verdict") or "2027-01-17")}
    for r in rows:
        if r["graded_at"] is None:
            out["open"] += 1
            continue
        if r["result"] not in ("won", "lost"):
            continue
        out["n"] += 1
        out["won"] += r["result"] == "won"
        out["way1"] += float(r["way1_pnl"] or 0)
        out["way2"] += float(r["way2_pnl"] or 0)
        out["filled"] += int(r["way2_through"] or 0)
        out["touched"] += int(r["way2_touched"] or 0)
        out["missed"] += int(r["result"] == "won" and not r["way2_through"])
        k = out["kinds"].setdefault(r["kind"] or "Other", {"n": 0, "way1": 0.0, "way2": 0.0, "filled": 0})
        k["n"] += 1
        k["way1"] += float(r["way1_pnl"] or 0)
        k["way2"] += float(r["way2_pnl"] or 0)
        k["filled"] += int(r["way2_through"] or 0)
    return out
