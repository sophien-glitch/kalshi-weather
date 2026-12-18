"""Pinnacle's game odds next to Kalshi's prices (Nov 30): practice only, one bet a game at
the first price the app saw, graded after the fee, never on Bet now."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from kweather import pinnacle
from kweather.config import load_config
from kweather.digest import render_pinnacle_practice, write_digest
from kweather.settle import settle_pending
from kweather.storage import DB
from tests.test_sports_combos import setup

NOW = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
START = NOW + timedelta(hours=6)


def mkt(label, ask, size=300, code=None):
    code = code or label[:3].upper()
    return {"ticker": f"KXNBAGAME-26NOV30BOSPHI-{code}", "event_ticker": "KXNBAGAME-26NOV30BOSPHI",
            "label": label, "yes_ask": ask, "yes_ask_size": size}


MAP = {"Boston": "Boston Celtics", "Philadelphia": "Philadelphia 76ers"}


def ev(home_p):
    return {"_probs": {"Philadelphia 76ers": home_p, "Boston Celtics": 1 - home_p}}


class Pick(unittest.TestCase):
    cfg = load_config()

    def pick(self, ms, pin, books=None, start=START):
        return pinnacle.practice_pick(ms, MAP, pin, books, self.cfg, NOW, start)

    def test_picks_the_team_pinnacle_likes_more_than_kalshi(self):
        ms = [mkt("Boston", 0.42), mkt("Philadelphia", 0.55)]
        p = self.pick(ms, ev(0.62), ev(0.60))
        self.assertEqual(p["label"], "Philadelphia")
        self.assertAlmostEqual(p["prob"], 0.62)
        self.assertAlmostEqual(p["books_prob"], 0.60)
        self.assertAlmostEqual(p["ev_cents"], (0.62 - 0.55 - 0.02) * 100)

    def test_needs_the_bar_after_the_fee(self):
        # 57% vs 55c: 2c ahead before the 2c fee, so nothing.
        self.assertIsNone(self.pick([mkt("Boston", 0.45), mkt("Philadelphia", 0.55)], ev(0.57)))

    def test_not_once_the_game_starts_or_thin_or_out_of_range(self):
        ms = [mkt("Boston", 0.42), mkt("Philadelphia", 0.55)]
        self.assertIsNone(self.pick(ms, ev(0.70), start=NOW + timedelta(minutes=5)))
        self.assertIsNone(self.pick([mkt("Boston", 0.42), mkt("Philadelphia", 0.55, size=5)], ev(0.70)))
        self.assertIsNone(self.pick([mkt("Boston", 0.01), mkt("Philadelphia", 0.99)], ev(0.0)))


class Credits(unittest.TestCase):
    def test_keeps_credits_for_the_real_picks(self):
        sc = {"pinnacle": {"enabled": True, "keep_credits": 100}}
        self.assertTrue(pinnacle.credits_ok(sc, "340"))
        self.assertTrue(pinnacle.credits_ok(sc, None))
        self.assertFalse(pinnacle.credits_ok(sc, "99"))


class Record(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.cfg = load_config()

    def tearDown(self):
        self.d.cleanup()

    def test_one_bet_a_game_at_the_first_price(self):
        p = {"ticker": "KXNBAGAME-26NOV30BOSPHI-PHI", "event_ticker": "KXNBAGAME-26NOV30BOSPHI",
             "label": "Philadelphia", "side": "yes", "prob": 0.62, "books_prob": 0.6, "price": 0.55,
             "fee": 0.02, "ev_cents": 5.0}
        self.assertEqual(pinnacle.record(self.db, NOW.isoformat(), "NBA", "2026-11-30", p), 1)
        self.assertEqual(pinnacle.record(self.db, NOW.isoformat(), "NBA", "2026-11-30",
                                         dict(p, price=0.50, ticker="KXNBAGAME-26NOV30BOSPHI-BOS")), 0)
        rows = self.db.q("SELECT * FROM pinnacle_practice")
        self.assertEqual((len(rows), rows[0]["price"]), (1, 0.55))

    def test_graded_one_share_after_the_fee_and_judged_against_price(self):
        for i, res in enumerate(("yes", "yes", "no")):
            p = {"ticker": f"KXNBAGAME-26NOV30G{i}-PHI", "event_ticker": f"KXNBAGAME-26NOV30G{i}",
                 "label": "Philadelphia", "side": "yes", "prob": 0.62, "books_prob": None, "price": 0.55,
                 "fee": 0.02, "ev_cents": 5.0}
            pinnacle.record(self.db, NOW.isoformat(), "NBA", "2026-11-30", p)
            self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (p["ticker"], p["event_ticker"], res, "", ""))

        class K:
            def event_markets(self, ev):
                return []
        settle_pending(self.db, K(), datetime(2026, 12, 2, 12, tzinfo=timezone.utc), self.cfg)
        s = pinnacle.stats(self.db)["NBA"]
        self.assertEqual((s["n"], s["won"]), (3, 2))
        self.assertAlmostEqual(s["break_even"], 0.57)
        self.assertAlmostEqual(s["pnl"], 2 * 0.45 - 0.55 - 3 * 0.02, places=4)
        html = render_pinnacle_practice({"pinnacle": pinnacle.stats(self.db)}, self.cfg)
        self.assertIn("Won 2 of 3 (67%) · needs 57% to break even", html)
        self.assertIn(">Still collecting<", html)   # Dec 16: under 100 finished picks

    def test_off_shows_nothing(self):
        cfg = dict(self.cfg, sports=dict(self.cfg["sports"], pinnacle={"enabled": False}))
        self.assertEqual(render_pinnacle_practice({}, cfg), "")


class EndToEnd(unittest.TestCase):
    def test_read_with_the_books_logged_as_practice_never_a_pick(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, http = setup(d)
            pin_calls = [u for u in http.calls if "the-odds-api" in u]
            self.assertTrue(db.q("SELECT 1 FROM pinnacle_odds"))
            logged = db.q("SELECT * FROM pinnacle_practice")
            self.assertTrue(logged)  # the demo's mispriced game
            self.assertFalse({r["ticker"] for r in logged} - {r["ticker"] for r in db.q("SELECT ticker FROM evaluations")})
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            self.assertIn("<b>Pinnacle check <i class='vdue'>Verdict Dec 21</i></b>", open(path).read())
            self.assertTrue(pin_calls)

    def test_off_means_no_extra_credit(self):
        with tempfile.TemporaryDirectory() as d:
            import kweather.config as kc
            real = kc.load_config

            def off():
                c = real()
                return dict(c, sports=dict(c["sports"], pinnacle={"enabled": False}))
            try:
                import tests.test_sports_combos as t
                t.load_config = off
                cfg, cities, db, http = setup(d)
            finally:
                t.load_config = real
            self.assertFalse(db.q("SELECT name FROM sqlite_master WHERE name='pinnacle_odds'")
                             and db.q("SELECT 1 FROM pinnacle_odds"))


if __name__ == "__main__":
    unittest.main()
