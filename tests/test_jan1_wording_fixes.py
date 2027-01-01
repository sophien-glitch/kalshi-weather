"""Jan 1 (her "Yes to both", on the Dec 31 drawing): four wording fixes.
1. Picks, How this works: says plainly that small-gain picks show 8 at a time and bigger-gain picks
   always show, and calls the Watchlist kind thin-day picks (Bet now cards carry a "Small gain" tag).
2. Bet now's line recounts live when a card leaves before the next update (game started, past its
   Max price, or left for Missed), and says the next update fills the place.
3. Record: a count of 1,000 or more keeps its comma ("beat the close 1,003 of 3,020").
4. Reflect's change line for Dec 31 no longer says "on top of the 8".
Pick rules, totals, bets.py accounting and Game day don't change."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from kweather import changes
from kweather.digest import SEG_JS, render_closing, _pick_card
from kweather.page_check import RETIRED

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js")


class HowThisWorks(unittest.TestCase):
    def test_words(self):
        import inspect
        from kweather import digest
        src = inspect.getsource(digest.render_picks)
        self.assertIn("every pick with a bigger gain shows. Small-gain picks show the ", src)
        self.assertIn("When you bet one or its game starts, the next update puts the next likeliest in its place.", src)
        self.assertIn("Thin-day picks don't show on Bet now", src)
        self.assertNotIn("every pick that clears the bar shows", src)
        self.assertNotIn("\"Small picks don't show on Bet now", src)

    def test_old_words_retired(self):
        self.assertIn("every pick that clears the bar shows", RETIRED)
        self.assertIn("Small picks don't show on Bet now", RETIRED)


class Comma(unittest.TestCase):
    def test_thousands(self):
        html = render_closing({"closing": {"alt": {"name": "Sportsbook alternate line", "beat": 1003, "n": 3020,
                                                   "cents": 0.0, "moved": 0.0}}})
        self.assertIn("beat the close 1,003 of 3,020", html)


class ChangeLine(unittest.TestCase):
    def test_reworded(self):
        txt = " ".join(t for d, tag, t in changes.CHANGES if d == "2026-12-31" and tag == "Look")
        self.assertIn("which isn't part of the 8", txt)
        self.assertNotIn("on top of the 8", txt)
        self.assertTrue(any(d == "2027-01-01" for d, _, _ in changes.CHANGES))


class CardKinds(unittest.TestCase):
    def test_script_and_line(self):
        self.assertIn("function moreLine()", SEG_JS)
        self.assertIn("moreLine();", SEG_JS)
        from kweather import digest
        import inspect
        self.assertIn("data-more='{more}'", inspect.getsource(digest.render_picks))
        self.assertIn("data-ck='likely'", inspect.getsource(digest._pick_card))


@unittest.skipUnless(shutil.which("node"), "needs Node")
class LiveLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = SEG_JS
        i = s.index("var MORE=null;")
        j = s.index("window.kwSeg=function")
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "more.js")
            open(f, "w").write(s[i:j])
            out = subprocess.run(["node", os.path.join(HERE, "moreline_harness.js"), os.path.join(HERE, "minidom.js"), f],
                                 capture_output=True, text=True, timeout=60)
            if out.returncode:
                raise AssertionError(out.stderr[-800:])
            cls.out = json.loads(out.stdout)

    def test_nothing_left_keeps_the_build_line(self):
        self.assertEqual(self.out["start"], "Showing the 8 likeliest and 1 with a bigger gain. 24 more passed but aren't shown.")

    def test_game_started_matches_the_drawing(self):
        self.assertEqual(self.out["started"], "Showing the 7 likeliest and 1 with a bigger gain. 1 left when its game started, "
                                              "and the next update fills its place. 24 more passed but aren't shown.")

    def test_past_max_price_counts_too(self):
        self.assertEqual(self.out["pastmax"], "Showing the 6 likeliest and 1 with a bigger gain. 1 left when its game started "
                                              "and 1 moved past its Max price, and the next update fills their places. "
                                              "24 more passed but aren't shown.")

    def test_moved_to_missed(self):
        self.assertIn("Showing the 5 likeliest and 1 with a bigger gain. 1 left when its game started, 1 moved past its "
                      "Max price and 1 left Bet now", self.out["parked"])

    def test_back_restores_the_build_line(self):
        self.assertEqual(self.out["back"], self.out["start"])

    def test_bigger_gain_leaving_fills_no_place(self):
        self.assertEqual(self.out["bigonly"], "Showing the 8 likeliest. 1 left when its game started. 24 more passed but aren't shown.")


if __name__ == "__main__":
    unittest.main()
