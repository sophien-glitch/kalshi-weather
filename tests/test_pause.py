"""Paused smaller-bet types: kept off the page while Kalshi's price moves against them."""
import os
import tempfile
import unittest

from kweather.closing import paused_types, proven_types, save_start
from kweather.config import load_config
from kweather.storage import DB
from kweather.topup import top_up
from tests.test_smaller import DAY, NOW, Up, ev

START = "2026-11-24T23:00:00+00:00"
BEFORE = "2026-11-24T22:30:00+00:00"


def settled(db, ticker, tier="smaller", price=0.80, close=0.80, result="lost", pnl=-0.81):
    db.x("""INSERT INTO picks (created_at, run_id, category, ticker, event_ticker, side, price, prob,
             result, pnl_dollars, tier) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
         (NOW.isoformat(), 0, "props", ticker, ticker.rsplit("-", 1)[0], "no", price, 0.85, result, pnl, tier))
    save_start(db, ticker, START)
    db.x("INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, price) VALUES (?,?,?,?,?,?)",
         (0, BEFORE, "props", ticker, "no", close))


class Pause(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        pk = cfg["picks"]
        self.cfg = dict(cfg, picks=dict(pk, smaller=dict(pk["smaller"], aim=3),
                                        pause={"enabled": True, "min_picks": 4, "min_move_cents": 0}))
        self.up = Up(self.db, self.cfg)

    def tearDown(self):
        self.d.cleanup()

    def fill(self, series, n, close, result="lost", pnl=-0.81):
        for i in range(n):
            settled(self.db, f"{series}-26NOV20AAABBB-AAAP{i}-40", close=close, result=result, pnl=pnl)

    def test_flat_price_and_losing_is_paused(self):
        self.fill("KXNFLRECYDS", 4, close=0.80)
        got = paused_types(self.db, self.cfg)
        self.assertIn(("KXNFLRECYDS", "no"), got)
        self.assertEqual(got[("KXNFLRECYDS", "no")]["name"], "NFL receiving yards")

    def test_price_moving_our_way_is_not_paused_even_when_losing(self):
        self.fill("KXNBAPTS", 4, close=0.83)
        self.assertEqual(paused_types(self.db, self.cfg), {})

    def test_winning_type_is_not_paused(self):
        self.fill("KXNBAREB", 4, close=0.79, result="won", pnl=0.19)
        self.assertEqual(paused_types(self.db, self.cfg), {})

    def test_too_few_bets_is_not_paused(self):
        self.fill("KXNBAAST", 3, close=0.78)
        self.assertEqual(paused_types(self.db, self.cfg), {})

    def test_off_by_default(self):
        self.fill("KXNFLRECYDS", 4, close=0.80)
        self.assertEqual(paused_types(self.db, dict(self.cfg, picks={})), {})

    def test_top_up_logs_paused_type_as_practice_and_fills_with_others(self):
        self.fill("KXNFLRECYDS", 4, close=0.80)
        ev(self.db, "KXNFLRECYDS-26NOV24SASSAC-SASCASTLE5-40", ev_c=4.0)
        ev(self.db, "KXNBAREB-26NOV24SASSAC-SACSABONIS10-12", ev_c=3.0)
        out = top_up(self.up, 1, set())
        self.assertEqual((out["added"], out["paused"]), (1, 1))
        rows = {r["ticker"].split("-")[0]: r for r in
                self.db.q("SELECT ticker, tier FROM picks WHERE market_date=?", (DAY,))}
        self.assertEqual(rows["KXNFLRECYDS"]["tier"], "paused")
        self.assertEqual(rows["KXNBAREB"]["tier"], "smaller")
        shown = [r["ticker"] for r in self.db.q("SELECT ticker FROM evaluations WHERE flagged=1")]
        self.assertEqual(shown, ["KXNBAREB-26NOV24SASSAC-SACSABONIS10-12"])



class StepUp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        self.cfg = dict(cfg, picks=dict(cfg["picks"], step_up={"enabled": True, "min_picks": 4,
                                                               "min_move_cents": 0.25, "shares": 2}))

    def tearDown(self):
        self.d.cleanup()

    def fill(self, series, n, close, result="won", pnl=0.19):
        for i in range(n):
            settled(self.db, f"{series}-26NOV20AAABBB-AAAP{i}-40", close=close, result=result, pnl=pnl)

    def test_price_moving_our_way_and_winning_steps_up(self):
        self.fill("KXNBAREB", 4, close=0.82)
        got = proven_types(self.db, self.cfg)
        self.assertEqual(list(got), [("KXNBAREB", "no")])
        self.assertEqual(got[("KXNBAREB", "no")]["name"], "NBA rebounds")

    def test_lucky_streak_without_price_moving_doesnt(self):
        self.fill("KXNBA3PT", 4, close=0.80)          # won, but Kalshi's price didn't move our way
        self.assertEqual(proven_types(self.db, self.cfg), {})

    def test_price_moving_but_losing_doesnt(self):
        self.fill("KXNBAPTS", 4, close=0.83, result="lost", pnl=-0.81)
        self.assertEqual(proven_types(self.db, self.cfg), {})

    def test_too_few_and_off_by_default(self):
        self.fill("KXNBAREB", 3, close=0.82)
        self.assertEqual(proven_types(self.db, self.cfg), {})
        self.fill("KXNBAAST", 4, close=0.82)
        self.assertEqual(proven_types(self.db, dict(self.cfg, picks={})), {})

    def test_share_count_on_the_page(self):
        from kweather.digest import order_plan
        cfg = load_config()
        pk = cfg["picks"]
        cfg = dict(cfg, picks=dict(pk, step_up={"shares": 2},
                                   order=dict(pk["order"], _kind_ok={"props|KXNBAPTS|no"})))
        p = {"category": "props", "side": "no", "price": 0.84, "ev_cents": 3.0,
             "ticker": "KXNBAPTS-26NOV20AAABBB-AAAP1-10"}
        self.assertEqual(order_plan(p, cfg, "small")[0], 2)
        self.assertEqual(order_plan(p, cfg, "small", warn=True)[0], 1)    # a warning still means 1
        other = dict(p, ticker="KXNBAAST-26NOV20AAABBB-AAAP1-6")
        self.assertEqual(order_plan(other, cfg, "small")[0], 1)

    def test_held_back_series_never_steps_up(self):
        self.fill("KXNBAREB", 4, close=0.82)
        self.fill("KXNBAPTS", 4, close=0.82)
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], step_up=dict(self.cfg["picks"]["step_up"],
                                                                         held_back=["KXNBAREB"])))
        self.assertEqual(set(proven_types(self.db, cfg)), {("KXNBAPTS", "no")})

    def test_rebounds_no_get_one_share(self):
        # Dec 15, her rule: only kinds that are Ahead (100+ Bet now picks in 3 weeks, up after
        # fees) get more than 1 share; rebounds No isn't one.
        from kweather.digest import order_plan
        cfg = load_config()
        pk = cfg["picks"]
        cfg = dict(cfg, picks=dict(pk, order=dict(pk["order"], _kind_ok={"props|KXNBAPTS|no",
                                                                           "props|KXNBAREBAST|no"})))
        p = {"category": "props", "side": "no", "price": 0.60, "ev_cents": 9.0,
             "ticker": "KXNBAREB-26DEC01AAABBB-AAAP1-10"}
        self.assertEqual(order_plan(p, cfg, "pick")[0], 1)
        self.assertEqual(order_plan(p, cfg, "small")[0], 1)
        pts = dict(p, ticker="KXNBAPTS-26DEC01AAABBB-AAAP1-15")
        self.assertEqual(order_plan(pts, cfg, "pick")[0], 3)

    def test_weather_kept_off_bet_now(self):
        from kweather.digest import is_hidden
        cfg = load_config()
        self.assertTrue(is_hidden({"category": "weather", "side": "no", "tier": "edge"}, cfg))
        self.assertFalse(is_hidden({"category": "props", "side": "no", "tier": "edge"}, cfg))


if __name__ == "__main__":
    unittest.main()
