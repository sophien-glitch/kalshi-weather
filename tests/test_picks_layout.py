"""Dec 7: the Picks tab opens with the picks, not a block of rules."""
import os
import subprocess
import sys
import unittest

from kweather.config import load_config
from kweather.digest import _when_picks_come

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PicksFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    def test_rules_fold_under_the_picks(self):
        p = self.page
        a, b = p.index("id='picks'"), p.index("id='mine'")
        picks = p[a:b]
        rules = picks.index("Each pick shows what to enter on Kalshi")
        fold = picks.index("<summary>How picks work</summary>")
        self.assertLess(fold, rules)                                   # inside the fold
        self.assertLess(picks.index("<div class='day"), fold)          # after the picks
        self.assertLess(fold, picks.index("How to read this page"))

    def test_title_says_picks(self):
        self.assertIn("<title>Kalshi picks</title>", self.page)
        self.assertNotIn("Kalshi weather</b>", self.page)

    def test_yes_props_note_says_which_show_and_why(self):
        self.assertIn("NBA points Yes and NBA threes Yes at 75c and up show as 1-share bets because their "
                      "practice record is ahead", self.page)
        self.assertNotIn("hidden because they&#x27;re behind", self.page)
        self.assertNotIn("hidden because they're behind", self.page)


class WhenPicksCome(unittest.TestCase):
    def test_names_the_odds_checks_and_game_day(self):
        msg = _when_picks_come(load_config(os.path.join(ROOT, "config.yaml")))
        self.assertIn("noon, 4 PM and 6:30 PM", msg)
        self.assertIn("NFL picks on game day", msg)

    def test_no_leagues_still_reads(self):
        self.assertEqual(_when_picks_come({}),
                         "NBA picks usually show in the afternoon. New picks come with each hourly update.")


if __name__ == "__main__":
    unittest.main()
