"""Dec 16 (text audit, her yes): the words check that runs at every update, and the empty
states drawn so their sentences get checked too."""
import os
import re
import subprocess
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kweather.config import load_config  # noqa: E402
from kweather import digest  # noqa: E402
from kweather.page_check import page_text, text_problems  # noqa: E402

TODAY = date(2026, 12, 16)


class DemoPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT, check=True,
                           capture_output=True, text=True)
        cls.out = r.stdout
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()
        cls.words = page_text(cls.page)

    def test_words_check_passes_on_the_demo(self):
        self.assertIn("Words check: no old wording, pointers and counts agree", self.out)

    def test_still_waiting_parts_add_up(self):
        m = re.search(r"Still waiting · (\d+) (\d+) practice-only still to play · (\d+) on Bet now still to "
                      r"play · (\d+) over, waiting for Kalshi to settle", self.words)
        self.assertTrue(m, "Still waiting summary missing")
        total, a, b, c = map(int, m.groups())
        self.assertEqual(total, a + b + c)

    def test_open_practice_counts_agree(self):
        a = re.search(r"(\d+) practice-only picks? still to play", self.words)
        b = re.search(r"Open practice picks · (\d+)", self.words)
        self.assertTrue(a and b)
        self.assertEqual(a.group(1), b.group(1))
        self.assertIn("Record › Practice › Open practice picks", self.words)

    def test_audit_wording(self):
        w = self.words
        self.assertIn("New picks can come with any update.", w)
        self.assertIn("You haven't bet any of today's picks yet.", w)
        self.assertIn("Still collecting: under 100 finished picks, or tracked under 3 weeks (3 game weeks for football).", w)
        self.assertIn("It goes back only when you say so.", w)
        self.assertRegex(w, r"Verdict due (Dec|Jan)")   # Dec 29: the last Dec verdict passed
        self.assertIn("Is it beating Kalshi? All-time, app picks", w)
        self.assertIn("NBA points Yes (part of Player props)", w)
        self.assertIn("id='seencard' hidden", self.page)   # hidden until a pick finishes
        for bad in ("contract", "+0.0¢", "Give it about", "Bar raised", "Add 0 more", "fell 0¢"):
            self.assertNotIn(bad, w, bad)


class Catches(unittest.TestCase):
    def test_each_kind_of_problem(self):
        page = ("<main><section id='picks'><p>Add 0 more. 10 contracts. Price fell 0¢. Since Dec 30 the app "
                "started. A pretend 10 shares bet. They're under Record › Practice › Old list.</p></section>"
                "<section id='record'><div class='lbl'>Practice</div>"
                "<details><summary>Still waiting · 9</summary></details></section></main>")
        p = " | ".join(text_problems(page, TODAY, None, (8, [4, 3, 2])))
        for want in ("'contract'", "Add 0 more", "fell 0¢", "future: 'Since Dec 30'", "isn't at 1 share", "says pretend",
                     "isn't there: 'Old list'", "Still waiting says 8 but its parts add to 9",
                     "Still waiting shows 9"):
            self.assertIn(want, p)

    def test_a_good_page_has_no_problems(self):
        page = ("<section id='picks'><p>3 practice-only picks still to play. They're under Record › Practice "
                "› Open practice picks.</p></section><section id='record'><div class='lbl'>Practice</div>"
                "<details><summary>Open practice picks · 3</summary></details>"
                "<details><summary><b>Still waiting · 5</b></summary></details><p>Since Dec 5 the app logs one.</p>"
                "</section>")
        self.assertEqual(text_problems(page, TODAY, 3, (5, [3, 1, 1])), [])


class EmptyStates(unittest.TestCase):
    """Draw the parts of the page with nothing in them, so their sentences get checked too."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config()

    def _ok(self, html):
        # A part alone has no Record. Dec 28: a dated line that starts after the fixed TODAY (the spreads and
        # totals test, "since Dec 28") isn't an empty-state sentence, so it's left to the dated tests.
        probs = [p for p in text_problems(html, TODAY) if "isn't there" not in p and "a date in the future" not in p]
        self.assertEqual(probs, [])
        return page_text(html)

    def test_no_picks(self):
        w = self._ok(digest.render_picks({"picks": [], "likely": [], "vs_market": {}, "mine": {}}, self.cfg, TODAY))
        self.assertIn("No picks right now.", w)
        self.assertIn("New picks can come with any update.", w)
        self.assertNotIn("practice-only pick still to play", w)

    def test_empty_practice_tests(self):
        for fn in (digest.render_cut_practice, digest.render_waiting_practice, digest.render_pinnacle_practice,
                   digest.render_safer_practice, digest.render_sure5_practice, digest.render_hourly_practice):
            html = fn({}, self.cfg)
            if html:
                # Dec 25: hourly weather's real-price rows say "since Dec 21", so check as of today's build.
                self.assertEqual([p for p in text_problems(html, date(2026, 12, 25)) if "isn't there" not in p], [])
                w = page_text(html)
                self.assertTrue("Nothing logged yet." in w or "Nothing finished yet" in w or "Verdict due" in w,
                                fn.__name__)

    def test_labels_mean_one_thing(self):
        self.assertEqual(digest._test_label(36, 17, -1.2), "Still collecting")   # the Pinnacle case
        self.assertEqual(digest._test_label(150, 10, 3.0), "Still collecting")
        self.assertEqual(digest._test_label(150, 25, 3.0), "Ahead")
        self.assertEqual(digest._test_label(150, 25, -3.0), "Behind")
        self.assertEqual(digest._test_label(5, 2, 0, back=True), "Can come back")

    def test_even_never_shows_zero_cents(self):
        self.assertEqual(digest._sc_even(0.02, "a share"), "even so far")
        self.assertEqual(digest._sc_even(-1.25, "a share"), "−1.2¢ a share")
        self.assertEqual(digest._stat_words({"n": 4, "won": 2, "avg_cents": 0.0}), "won 2 of 4 · even so far")


if __name__ == "__main__":
    unittest.main()
