"""Picks the books' own far-line prices cut (Nov 30): logged as practice, graded against the
price paid, and back on the page only after beating that price for long enough."""
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather.closing import cut_ready, cut_stats
from kweather.config import load_config
from kweather.digest import render_cut_practice
from kweather.props import CUT_SCHEMA
from kweather.settle import settle_pending
from kweather.storage import DB


def row(db, i, day, price=0.85, fee=0.01, result=None, series="KXNBAREB"):
    pnl = None if result is None else ((1 - price - fee) if result == "won" else (-price - fee))
    db.x("""INSERT INTO cut_practice (created_at, ticker, event_ticker, market_date, label, side, prob,
            price, fee, ev_cents, kind, result, pnl_dollars) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         ("2026-11-30T12:00:00+00:00", f"{series}-26NOV30AAABBB-AAAP{i}-10", f"{series}-26NOV30AAABBB",
          day, f"Player {i} 10+ rebounds", "no", 0.9, price, fee, 3.0, "smaller", result, pnl))


class Cut(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.db.x(CUT_SCHEMA)
        cfg = load_config()
        self.cfg = dict(cfg, picks=dict(cfg["picks"], cut_practice={"enabled": True, "min_days": 14,
                                                                    "min_picks": 30}))

    def tearDown(self):
        self.d.cleanup()

    def fill(self, n, wins, days=14, price=0.85):
        start = date(2026, 11, 30)
        for i in range(n):
            day = (start + timedelta(days=i * (days - 1) // max(1, n - 1))).isoformat()
            row(self.db, i, day, price=price, result="won" if i < wins else "lost")

    def test_win_rate_is_judged_against_price_paid(self):
        # 87% wins at 85c + 1c fee: break-even is 86%, so 26 of 30 beats it ...
        self.fill(30, 26)
        s = cut_stats(self.db)[("KXNBAREB", "no")]
        self.assertAlmostEqual(s["break_even"], 0.86)
        self.assertAlmostEqual(s["win_rate"], 26 / 30)
        self.assertIn(("KXNBAREB", "no"), cut_ready(self.db, self.cfg))

    def test_many_wins_that_dont_beat_the_price_stay_practice(self):
        # ... but 25 of 30 (83%) wins a lot and still loses money at that price.
        self.fill(30, 25)
        self.assertLess(cut_stats(self.db)[("KXNBAREB", "no")]["pnl"], 0)
        self.assertEqual(cut_ready(self.db, self.cfg), {})

    def test_needs_two_weeks_and_enough_bets(self):
        self.fill(30, 29, days=7)
        self.assertEqual(cut_ready(self.db, self.cfg), {})
        self.db.x("DELETE FROM cut_practice")
        self.fill(20, 20)
        self.assertEqual(cut_ready(self.db, self.cfg), {})

    def test_off_by_default(self):
        self.fill(30, 29)
        cfg = dict(self.cfg, picks=dict(self.cfg["picks"], cut_practice={"enabled": False}))
        self.assertEqual(cut_ready(self.db, cfg), {})

    def test_graded_one_share_after_the_fee(self):
        row(self.db, 1, "2026-11-30", price=0.85, fee=0.01)
        row(self.db, 2, "2026-11-30", price=0.85, fee=0.01)
        t = [r["ticker"] for r in self.db.q("SELECT ticker FROM cut_practice ORDER BY ticker")]
        for tk, res in zip(t, ("no", "yes")):
            self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (tk, tk.rsplit("-", 1)[0], res, "", ""))

        class K:
            def event_markets(self, ev):
                return []
        settle_pending(self.db, K(), datetime(2026, 12, 2, 12, tzinfo=timezone.utc), self.cfg)
        got = {r["ticker"]: (r["result"], r["pnl_dollars"]) for r in self.db.q("SELECT * FROM cut_practice")}
        self.assertEqual(got[t[0]][0], "won")
        self.assertEqual(got[t[1]][0], "lost")
        self.assertGreater(got[t[0]][1], 0.13)
        self.assertLess(got[t[1]][1], -0.85)

    def test_page_shows_win_rate_next_to_break_even(self):
        self.fill(12, 11, days=4)
        row(self.db, 99, "2026-12-04")
        g = {"cut": cut_stats(self.db), "cut_back": cut_ready(self.db, self.cfg)}
        html = render_cut_practice(g, self.cfg)
        self.assertIn("Cut picks, practice only", html)
        self.assertIn("NBA rebounds No", html)
        self.assertIn("Won 11 of 12 (92%)", html)
        self.assertIn("needs 86% to break even", html)
        self.assertIn("4 days", html)
        self.assertIn("1 waiting", html)
        self.assertIn("Still collecting", html)   # Dec 15, her rule: 100+ picks before a label
        self.assertEqual(render_cut_practice({"cut": {}}, dict(self.cfg, picks={})), "")
        self.assertIn("Nothing logged yet", render_cut_practice({"cut": {}}, self.cfg))


if __name__ == "__main__":
    unittest.main()
