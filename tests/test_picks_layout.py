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


class RecordOrder(unittest.TestCase):
    """Dec 7 Laws of UX review: your results come before the practice tests, which fold to one line."""

    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        p = open(os.path.join(ROOT, "output", "demo.html")).read()
        cls.rec = p[p.index("id='record'"):]

    def test_results_before_practice_tests(self):
        r = self.rec
        tests = r.index("<div class='lbl'>Practice tests</div>")
        self.assertLess(r.index("You vs the app"), tests)
        self.assertLess(r.index("Latest results"), tests)
        self.assertLess(tests, r.index("Is the math honest?"))

    def test_each_test_folds_to_one_line(self):
        r = self.rec
        self.assertIn("<details class='fold2 ptest'><summary><b>Hourly weather</b><span>Nothing finished yet", r)
        self.assertIn("<summary><b>Pinnacle check</b><span>1 finished · +$0.27 total, ahead after fees", r)
        self.assertNotIn("<div class='lbl'>Cut picks, practice only</div>", r)


class WholeSiteUX(unittest.TestCase):
    """Dec 7 Laws of UX pass on My bets and Combos: short intros, one name for each kind of
    result, and an empty Combos state that says when to look again."""

    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    def test_my_bets_intro_is_one_line(self):
        self.assertIn("Prices refresh every minute; new bets show at the next update.", self.page)
        self.assertNotIn("Every bet in your Kalshi account that isn't over yet", self.page)

    def test_same_names_on_my_bets_and_record(self):
        self.assertNotIn("Following app picks", self.page)
        self.assertNotIn("Your own calls", self.page)
        self.assertIn("App picks you bet", self.page)

    def test_combos_intro_folds(self):
        p = self.page
        a = p.index("<section id='combos'")
        combos = p[a:p.index("</section>", a)]
        self.assertIn("Combos built from legs the app likes", combos)
        fold = combos.index("How to read these, and the limits")
        self.assertGreater(combos.index("rarely beat their price"), fold)

    def test_empty_combos_say_when(self):
        self.assertIn("Combos are built from the day's picks, so they come with them.", self.page)
