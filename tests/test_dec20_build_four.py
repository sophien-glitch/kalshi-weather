"""Dec 20 (her "Build all four"): every pick that leaves Bet now for a practice-only reason stays in
Skipped with the reason; a practice pick that later shows on Bet now counts as a Bet now pick from
then, at that price; plain Reflect wording; commas on My bets; Temperature odds out of Experiments."""
import html as _h
import os
import tempfile
import unittest
from datetime import date

from kweather import counting
from kweather.config import load_config
from kweather.digest import LIVE_JS, drop_note, practice_drop, render_picks
from kweather.learning import practice_reason
from kweather.storage import DB

from tests.test_fresh_odds import AT_7PM, ODDS_6_35, ODDS_NOON, PTS
from tests.test_other_line import group_of, prop


class Skipped(unittest.TestCase):
    cfg = load_config()

    def test_a_bet_now_pick_on_old_odds_lands_in_skipped_with_why(self):
        old = prop(ticker=PTS, evaluated_at=AT_7PM, odds_at=ODDS_NOON, logged_at=AT_7PM)
        new = prop(evaluated_at=AT_7PM, odds_at=ODDS_6_35, logged_at=AT_7PM)
        g = {"picks": [old, new], "likely": [], "vs_market": {}, "mine": {},
             "betnow_counted": {(PTS, old["side"])}}
        h = _h.unescape(render_picks(g, self.cfg, date(2026, 12, 3)))
        self.assertEqual(group_of(h, PTS), "skip")
        self.assertIn("Dropped off: sportsbook odds over 3 hours old", h)
        self.assertIn("1 pick moved to Skipped because its sportsbook odds are over 3 hours old.", h)
        self.assertIn("data-keepwhy='1'", h)

    def test_never_on_bet_now_stays_off_the_page(self):
        old = prop(ticker=PTS, evaluated_at=AT_7PM, odds_at=ODDS_NOON, logged_at=AT_7PM)
        g = {"picks": [old], "likely": [], "vs_market": {}, "mine": {}, "betnow_counted": set()}
        h = render_picks(g, self.cfg, date(2026, 12, 3))
        self.assertNotIn(f"data-tk='{PTS}'", h)

    def test_reasons_and_note(self):
        p = prop(price=0.92, fee=0.02, evaluated_at=AT_7PM, odds_at=ODDS_6_35, logged_at=AT_7PM)
        self.assertEqual(practice_drop(p, self.cfg)[1],
                         "Dropped off: price now 93¢ or more with the fee, a practice-only price")
        two = [{"_why": ("odds", "x", "")}, {"_why": ("odds", "x", "")}, {"_why": ("form", "y", "")}]
        self.assertEqual(drop_note(two), "3 picks moved to Skipped: 2 because their sportsbook odds are over "
                                         "3 hours old; 1 because the player's latest games now point the other way.")
        self.assertEqual(drop_note([]), "")

    def test_live_prices_keep_the_reason(self):
        self.assertIn("el.dataset.keepwhy==='1'", LIVE_JS)


class Counting(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.cfg = load_config()

    def tearDown(self):
        self.d.cleanup()

    def add(self, ticker, created, price, odds_at, result=None):
        self.db.x("""INSERT INTO picks (created_at, category, ticker, event_ticker, market_date, label, side, prob,
                     price, fee, ev_cents, stake, result, pnl_dollars, odds_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (created, "props", ticker, ticker.rsplit("-", 1)[0], "2026-12-03", "x 25+", "no", 0.9, price,
                   0.01, 5, 1, result, (1 - price - 0.01) if result == "won" else None, odds_at))

    def ev(self, ticker, at, price, odds_at, flagged=1):
        self.db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, ticker, side, prob, price, fee,
                     ev_cents, flagged, odds_at) VALUES (1,?,?,?,?,?,?,?,?,?,?)""",
                  (at, "props", ticker, "no", 0.9, price, 0.01, 5, flagged, odds_at))

    def test_old_odds_pick_later_on_bet_now_counts_from_then(self):
        # first logged at 7 PM on noon odds (practice), then flagged at 7 PM on 6:35 PM odds (Bet now)
        self.add(PTS, "2026-12-03T23:30:00+00:00", 0.78, ODDS_NOON, result="won")
        self.ev(PTS, "2026-12-03T23:30:00+00:00", 0.78, ODDS_NOON)
        self.ev(PTS, AT_7PM, 0.80, ODDS_6_35)
        r = dict(self.db.q("SELECT * FROM picks")[0])
        self.assertIsNotNone(practice_reason(r, self.cfg))
        self.assertEqual(counting.promote(self.db, self.cfg), 1)
        r = dict(self.db.q("SELECT * FROM picks")[0])
        self.assertEqual((r["price"], r["created_at"], r["practice_price"]), (0.80, AT_7PM, 0.78))
        self.assertIsNone(practice_reason(r, self.cfg))
        self.assertAlmostEqual(r["pnl_dollars"], 0.18, places=2)   # 1 share at 80¢, won, after Kalshi's 2¢ fee
        self.assertEqual(counting.promote(self.db, self.cfg), 0)   # once

    def test_never_on_bet_now_stays_practice(self):
        self.add(PTS, "2026-12-03T23:30:00+00:00", 0.78, ODDS_NOON)
        self.ev(PTS, "2026-12-03T23:30:00+00:00", 0.78, ODDS_NOON)
        self.assertEqual(counting.promote(self.db, self.cfg), 0)
        self.assertEqual(self.db.q("SELECT price FROM picks")[0]["price"], 0.78)


class Wording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, os.path.join(root, "run.py"), "demo"], cwd=root, check=True,
                       capture_output=True)
        cls.page = open(os.path.join(root, "output", "demo.html")).read()

    def test_temperature_odds_has_its_own_heading_outside_experiments(self):
        p = self.page
        exp = p.index("<b>Experiments</b>")
        end = p.index("</details>", p.index("</summary>", exp))
        self.assertNotIn("id='ranges'", p[exp:end])
        self.assertIn("<h3 id='ranges'>Temperature odds by city</h3>", p)
        self.assertIn("Long-shot No and tennis", p)


if __name__ == "__main__":
    unittest.main()
