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
        # Dec 14: one help fold, "How this works", holds the share rules too.
        fold = picks.index("<summary>How this works</summary>")
        self.assertLess(fold, rules)                                   # inside the fold
        self.assertLess(picks.index("<div class='day"), fold)          # after the picks
        self.assertEqual(picks.count("<details class='more'"), 1)      # one help fold, not two
        self.assertNotIn("How picks work", picks)
        self.assertNotIn("How to read this page", picks)

    def test_title_says_picks(self):
        self.assertIn("<title>Kalshi picks</title>", self.page)
        self.assertNotIn("Kalshi weather</b>", self.page)

    def test_yes_props_note_says_which_show_and_why(self):
        # Dec 14: no share count here; points Yes gets 2, so "1-share bets" was wrong.
        self.assertIn("NBA points Yes and NBA threes Yes at 75c and up show on Bet now anyway because their "
                      "practice record is ahead", self.page)
        self.assertNotIn("hidden because they&#x27;re behind", self.page)
        self.assertNotIn("hidden because they're behind", self.page)


class WhenPicksCome(unittest.TestCase):
    def test_names_the_odds_checks_and_game_day(self):
        msg = _when_picks_come(load_config(os.path.join(ROOT, "config.yaml")))
        self.assertIn("noon, 4 PM, 6:30 PM and 9 PM", msg)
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
        tests = r.index("<b>Practice tests · ")
        self.assertLess(r.index("You vs the app"), tests)
        self.assertLess(r.index("Latest results"), tests)
        self.assertLess(tests, r.index("Is the math honest?"))

    def test_each_test_folds_to_one_line(self):
        r = self.rec
        self.assertIn("<details class='fold2 ptest'><summary><b>Hourly weather</b><span>Nothing finished yet", r)
        # The demo's one Pinnacle result depends on the day and hour the test runs (late at night
        # its made-up game hasn't finished yet), so only its shape is checked.
        self.assertRegex(r, r"<summary><b>Pinnacle check</b><span>(1 finished · [+−]\$\d+\.\d\d total, "
                            r"(ahead|behind) after fees|Nothing finished yet)")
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
        fold = combos.index("How these work")
        self.assertGreater(combos.index("rarely beat their price"), fold)

    def test_empty_combos_say_when(self):
        self.assertIn("Combos are built from the day's picks, so they come with them.", self.page)


class VisualUX(unittest.TestCase):
    """Dec 7, from Sophie's full-page screenshot: folds look tappable, labels are readable, pick rows
    are three lines, each tab is its own screen, and Record opens on results only."""

    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    def test_every_fold_has_a_chevron(self):
        self.assertIn("details>summary::after{", self.page)
        self.assertIn("details[open]>summary::after{transform:rotate(-135deg)", self.page)
        self.assertIn("details.more{background:var(--card);border:1px solid var(--line)", self.page)

    def test_section_labels_are_big_and_dark(self):
        css = self.page[self.page.index(".lbl{"):]
        css = css[:css.index("}")]
        self.assertNotIn("uppercase", css)
        self.assertIn("color:var(--ink)", css)

    def test_pick_rows_are_three_lines_without_expiry(self):
        p = self.page
        # a Bet now card (the demo's first card can be one you already hold, depending on the time)
        rows = []
        i = p.find("<summary class='prs'><span class='prm'><span class='prt'>")
        while i >= 0:
            rows.append((i, p[i:p.index("</summary>", i)]))
            i = p.find("<summary class='prs'><span class='prm'><span class='prt'>", i + 1)
        a, row = next(r for r in rows if "class='buyb " in r[1])
        self.assertLess(row.index("class='prt'"), row.index("class='prk'"))
        self.assertLess(row.index("class='prk'"), row.index("class='prl3'"))
        self.assertIn("pay up to", row)         # the right side says what to buy, in words
        self.assertIn("<b class='buy ", row)
        self.assertIn("edge", row)
        self.assertIn("data-kb=", p[p.rindex("<details", 0, a):a])   # the color bar
        self.assertNotIn("Expires", row)
        self.assertNotIn("xpires", p[p.index("id='picks'"):p.index("How this works")])

    def test_sort_and_fold_in_a_menu(self):
        p = self.page
        self.assertIn("<details class='menu'><summary>Sort: <span class='msort'>Game time</span>", p)
        menu = p[p.index("<details class='menu'>"):]
        self.assertLess(menu.index("class='sortbar'"), menu.index("</details>"))

    def test_tabs_are_screens(self):
        p = self.page
        self.assertIn("x.hidden=x!==s", p)
        self.assertNotIn("function onScroll", p)
        # without scripts (the emailed copy) every section still shows
        for sec in ("picks", "gameday", "mine", "record"):
            self.assertIn(f"<section id='{sec}'>", p)
        self.assertNotIn("<section id='mine' hidden", p)

    def test_game_day_has_no_legend_without_games(self):
        p = self.page
        gd = p[p.index("<section id='gameday'>"):]
        gd = gd[:gd.index("</section>")]
        self.assertIn("No games with your bets right now", gd)
        self.assertNotIn("What these mean", gd)

    def test_record_opens_on_results(self):
        r = self.page[self.page.index("<section id='record'>"):]
        self.assertIn("<b>What to trust</b>", r)
        self.assertIn("<b>Still waiting · ", r)
        self.assertNotIn("<div class='lbl'>What to trust</div>", r)
        # Dec 14 (on her yes): How you're doing, What to trust, Latest results, Still waiting.
        self.assertLess(r.index("How you're doing"), r.index("<b>What to trust</b>"))
        self.assertLess(r.index("<b>What to trust</b>"), r.index("Latest results"))
        self.assertLess(r.index("Latest results"), r.index("<b>Still waiting · "))


class LongTermBets(unittest.TestCase):
    def test_far_off_bets_fold(self):
        from datetime import date
        from kweather.digest import render_open_bets

        def row(tk, kind):
            return {"ticker": tk, "side": "yes", "contracts": 2, "price": 0.4, "status": "open",
                    "followed_pick": 0, "fees": 0.02, "kind": kind, "title": tk, "label": "", "legs": None,
                    "day": None, "last_at": None, "pnl": None}
        rows = [row("KXNBAGAME-26DEC08BOSNYK-BOS", "sports"), row("KXNBAMVP-27-SGA", "other"),
                row("KXNFLGAME-26DEC28NYGPHI-PHI", "sports")]
        b = {"rows": rows, "advice": {}, "updated_at": None}
        dates = {"KXNBAGAME-26DEC08BOSNYK-BOS": "2026-12-08", "KXNFLGAME-26DEC28NYGPHI-PHI": "2026-12-28"}
        h = render_open_bets(b, dates, date(2026, 12, 7))
        self.assertIn("Tonight and this week <span>1</span>", h)
        self.assertIn("Long-term bets · 2</summary>", h)
        fold = h[h.index("Long-term bets"):]
        self.assertIn("KXNBAMVP-27-SGA", fold)
        self.assertIn("KXNFLGAME-26DEC28NYGPHI-PHI", fold)
        self.assertNotIn("KXNBAGAME-26DEC08BOSNYK-BOS", fold)
