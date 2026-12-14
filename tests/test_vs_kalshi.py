import os
import tempfile
import unittest

from kweather.config import load_config
from kweather.digest import render_picks, render_vs_kalshi, weak_kinds
from kweather.market_check import scorecard, verdict
from kweather.storage import DB


class Verdicts(unittest.TestCase):
    def test_small_samples_say_too_few(self):
        self.assertEqual(verdict({"n": 5}), "Too few results to tell yet")

    def test_losing_after_fees_is_not_beating(self):
        d = {"n": 30, "z": 0.2, "pnl": -4.0, "move_cents": -2.0, "moves_n": 40}
        self.assertTrue(verdict(d).startswith("Not beating"))

    def test_real_edge_is_beating(self):
        d = {"n": 60, "z": 2.4, "pnl": 30.0, "move_cents": 1.5, "moves_n": 60}
        self.assertEqual(verdict(d), "Beating Kalshi so far")


class Scorecard(unittest.TestCase):
    def test_compares_wins_with_price_and_later_price(self):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            for i in range(25):
                won = "won" if i < 10 else "lost"
                db.x("""INSERT INTO picks (created_at, category, ticker, side, prob, price, fee, result, pnl_dollars)
                        VALUES ('2026-11-20T10:00', 'weather', ?, 'yes', 0.7, 0.5, 0.02, ?, ?)""",
                     (f"T{i}", won, 4.8 if won == "won" else -5.2))
                db.x("""INSERT INTO evaluations (evaluated_at, category, ticker, side, prob, price)
                        VALUES ('2026-11-20T15:00', 'weather', ?, 'yes', 0.6, 0.45)""", (f"T{i}",))
            c = scorecard(db)["weather"]
            self.assertEqual((c["n"], c["won"]), (25, 10))
            self.assertAlmostEqual(c["kalshi_said"], 0.5)
            self.assertAlmostEqual(c["move_cents"], -5.0)
            self.assertTrue(c["verdict"].startswith("Not beating"))


class Page(unittest.TestCase):
    def g(self):
        pick = {"category": "weather", "city": "Chicago", "ticker": "KXHIGHCHI-26NOV22-B40", "side": "yes",
                "prob": 0.7, "price": 0.5, "ev_cents": 10, "market_date": "2026-11-22", "label": "40-41°",
                "reason": "", "event_ticker": "KXHIGHCHI-26NOV22", "run_id": 1, "fee": 0.02,
                "contracts_available": 100, "logged_run": 1}
        vm = {"weather": {"name": "Weather", "n": 30, "win_rate": 0.38, "kalshi_said": 0.4, "moves_n": 40,
                          "move_cents": -2.9, "verdict": "Not beating Kalshi: skip these or go tiny"}}
        return {"picks": [pick], "likely": [], "vs_market": vm, "mine": {}}

    def test_weak_types_are_flagged_and_tucked_away(self):
        g = self.g()
        # Dec 14: the tag goes by kind (series and side, last 3 weeks), not the whole category.
        g["kind_health"] = {"weather": {"name": "Weather", "n": 40, "won": 10, "avg_cents": -6.0,
                                        "z": -2.0, "behind": True}}
        self.assertEqual(weak_kinds(g), {"weather"})
        from datetime import date
        cfg = load_config()
        cfg["picks"]["hidden_kinds"] = []   # this checks the Behind lately tuck-away
        cfg["picks"]["hide_weak_types"] = True
        html = render_picks(g, cfg, date(2026, 11, 22))
        self.assertIn("Behind lately", html)
        self.assertIn("hidden: practice only, still tracked", html)
        self.assertIn("Not beating Kalshi", render_vs_kalshi(g))

    def test_category_verdict_alone_no_longer_tags_picks(self):
        g = self.g()   # vs_market says weather isn't beating Kalshi, but no kind is behind
        from datetime import date
        cfg = load_config()
        cfg["picks"]["hidden_kinds"] = []
        cfg["picks"]["hide_weak_types"] = False
        html = render_picks(g, cfg, date(2026, 11, 22))
        self.assertNotIn("flag-weak", html)
        self.assertNotIn("Not beating Kalshi", html)

if __name__ == "__main__":
    unittest.main()
