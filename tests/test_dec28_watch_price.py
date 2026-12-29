"""Dec 28 evening (her yes, as its own change): a Watchlist / Practice pick that later clears the full
bar counts from the first update that showed it on Bet now, at Kalshi's price then, like every other
practice pick since Dec 20. Her condition: the rule-set tag and the buy now vs post 2c lower test
stay exactly as they were."""
import os
import unittest

from kweather import counting, exec_test
from kweather.config import load_config
from kweather.storage import DB

CFG = load_config()
PTS = "KXNBAPTS-26DEC28CLEPHI-CLEJHARDEN1-10"
TAG = "baseline_2026_12_27"
T0 = "2026-12-28T19:16:00+00:00"    # saved as a small pick (Watchlist)
T5 = "2026-12-28T22:16:00+00:00"    # clears the full bar: on Bet now
START = "2026-12-29T01:00:00+00:00"


class FakeUp:
    def __init__(self, db, now_iso, trades=None):
        self.db, self.cfg, self.now_iso = db, CFG, now_iso
        self.kalshi = self
        self._trades = trades or []

    def series(self, s):
        return {"fee_type": "quadratic"}

    def _get(self, path, params):
        return {"trades": self._trades}


def build(tag=TAG, result=None):
    db = DB(":memory:")
    counting.promote(db, CFG)          # the Dec 20 look-back is long done on her database
    db.x("""INSERT INTO picks (created_at, last_flagged_at, run_id, category, ticker, event_ticker, side, label, tier,
            price, prob, fee, ev_cents, market_date, stake, reason, rule_set, result)
            VALUES (?, ?, 1, 'props', ?, 'KXNBAPTS-26DEC28CLEPHI', 'yes',
                    'James Harden (Cleveland) 10+ points, Cleveland at Philadelphia', 'smaller',
                    0.84, 0.9, 0.01, 2.0, '2026-12-28', 10, 'Thin-day pick. The app gives this 90% to win.', ?, ?)""",
         (T0, T0, PTS, tag, result))
    db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee, ev_cents, flagged,
            reason, odds_at) VALUES (1, ?, 'props', ?, 'yes', 0.9, 0.84, 0.01, 2.0, 1,
            'Thin-day pick. The app gives this 90% to win.', '2026-12-28T17:00:00+00:00')""", (T0, PTS))
    db.x("INSERT INTO market_starts VALUES (?, ?)", (PTS, START))
    return db


def clear_bar(db):
    """The 5:16 PM update: the full bar is cleared, record() makes it a regular pick."""
    db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee, ev_cents, flagged,
            reason, odds_at) VALUES (5, ?, 'props', ?, 'yes', 0.93, 0.80, 0.0112, 6.9, 1,
            'Going by 4 sportsbooks (odds read 3:16 PM ET), James Harden gets 10+ points about 93%.',
            '2026-12-28T20:16:00+00:00')""", (T5, PTS))
    db.x("UPDATE picks SET tier='edge', last_flagged_at=? WHERE ticker=? AND tier IN ('smaller','eight','paused')",
         (T5, PTS))


def pick(db):
    return dict(db.q("SELECT * FROM picks WHERE ticker=?", (PTS,))[0])


class CountsAtItsBetNowPrice(unittest.TestCase):
    def test_moves_once_to_its_bet_now_price(self):
        db = build()
        clear_bar(db)
        self.assertEqual(counting.promote(db, CFG), 1)
        p = pick(db)
        self.assertEqual((p["price"], p["practice_price"], p["betnow_at"], p["practice_at"]), (0.80, 0.84, T5, T0))
        self.assertEqual(p["rule_set"], TAG)                        # her condition: the tag stays
        self.assertEqual(counting.promote(db, CFG), 0)              # counts once
        self.assertEqual(pick(db)["price"], 0.80)

    def test_a_finished_pick_moves_and_regrades_once(self):
        db = build(result="won")
        db.x("UPDATE picks SET pnl_dollars=1.4")
        clear_bar(db)
        self.assertEqual(counting.promote(db, CFG), 1)
        p = pick(db)
        self.assertEqual(p["price"], 0.80)
        self.assertGreater(p["pnl_dollars"], 1.4)                   # won from 80¢, not 84¢
        self.assertEqual(counting.promote(db, CFG), 0)

    def test_still_a_watchlist_pick_does_not_move(self):
        db = build()
        db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee, ev_cents, flagged,
                reason) VALUES (5, ?, 'props', ?, 'yes', 0.9, 0.80, 0.0112, 2.0, 1, 'Thin-day pick. Again.')""", (T5, PTS))
        self.assertEqual(counting.promote(db, CFG), 0)
        self.assertEqual(pick(db)["price"], 0.84)

    def test_older_untagged_picks_are_left_alone(self):
        db = build(tag=None)
        clear_bar(db)
        before = pick(db)
        counting.promote(db, CFG)
        self.assertEqual(pick(db), before)

    def test_after_the_game_starts_it_does_not_move(self):
        db = build()
        clear_bar(db)
        db.x("UPDATE market_starts SET start=? WHERE ticker=?", ("2026-12-28T22:00:00+00:00", PTS))
        self.assertEqual(counting.promote(db, CFG), 0)


class BuyingTestUnchanged(unittest.TestCase):
    """exec_test enrolls from the update's own prices before promote() runs (run.py), so its rows,
    start, prices and fills are the same with and without the move."""

    def run_night(self, with_fix):
        db = build()
        clear_bar(db)
        self.assertEqual(exec_test.enroll(FakeUp(db, T5), 5), 1)
        if with_fix:
            counting.promote(db, CFG)
        db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee, ev_cents,
                flagged, reason) VALUES (6, '2026-12-28T23:16:00+00:00', 'props', ?, 'yes', 0.93, 0.78, 0.0119, 8.0, 1,
                'Going by 4 sportsbooks.')""", (PTS,))
        self.assertEqual(exec_test.enroll(FakeUp(db, "2026-12-28T23:16:00+00:00"), 6), 0)
        db.x("UPDATE picks SET result='won'")
        trades = [{"yes_price_dollars": "0.77", "taker_outcome_side": "no", "created_time": "2026-12-28T23:30:00Z"}]
        exec_test.grade(FakeUp(db, "2026-12-29T05:00:00+00:00", trades))
        return [dict(r) for r in db.q("SELECT * FROM exec_test ORDER BY id")], exec_test.summary(db, CFG)

    def test_rows_and_summary_identical(self):
        a, sa = self.run_night(False)
        b, sb = self.run_night(True)
        self.assertEqual(a, b)
        self.assertEqual(sa, sb)
        self.assertEqual((a[0]["ask"], a[0]["start_at"], a[0]["rule_set"]), (0.80, START, TAG))


class LeavesAccountingAlone(unittest.TestCase):
    def test_bets_and_keep_settled_not_touched(self):
        src = open(counting.__file__).read()
        for word in ("bet_results", "keep_settled", "bets.py", "exec_test"):
            self.assertNotIn(word + " ", src.split("def _promote_watch")[1].split('"""', 2)[2])


if __name__ == "__main__":
    unittest.main()
