"""Dec 20 (her ask): the look check catches drift from the page's own rules, and the demo page
passes it except for findings already reported to her."""
import os
import subprocess
import sys
import unittest

from kweather import look_check as L

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Findings from the first run, reported to her on Dec 20 and waiting for her call. Take a line out
# once it's fixed; anything new fails this test.
KNOWN = set()   # Dec 20: both first-run findings fixed on her yes


def ids(html):
    return {r for r, _ in L.problems(html)}


class Rules(unittest.TestCase):
    def test_each_rule_catches_its_problem(self):
        self.assertIn("sizes", ids("<style>.a{font-size:13px}</style><p>Hi there</p>"))
        self.assertIn("folds", ids("<details><summary>A</summary><details><summary>B</summary></details></details>"))
        self.assertIn("names", ids("<p>Open Bet Now to see it</p>"))
        self.assertIn("jargon", ids("<p>EV is 3c</p>"))
        self.assertIn("jargon", ids("<p>Murray 15 pts</p>"))
        self.assertIn("pronouns", ids("<p>He scored 20</p>"))
        self.assertIn("dashes", ids("<p>Picks — all of them</p>"))
        self.assertIn("tone", ids("<p>Great night!</p>"))
        self.assertIn("numbers", ids("<p>1643 bets</p>"))
        self.assertIn("folds", ids("<details class='brow'><summary>A</summary><details><summary>B</summary>"
                                   "<details><summary>C</summary></details></details></details>"))
        self.assertIn("numbers", ids("<p>down -$1.20</p>"))
        self.assertIn("numbers", ids("<p>up $1.2 today</p>"))
        self.assertIn("jargon", ids("<script>x.textContent='Odds are stale now';</script>"))

    def test_clean_text_passes(self):
        ok = ("<style>.a{font-size:15px}</style><p>1,643 bets, −$31.44 after fees, +0.2¢ a share. "
              "Bet now, You have, Skipped. In 2026 the player's average was 18.</p>"
              "<details><summary>Practice</summary><p>Fine</p></details>")
        self.assertEqual(L.problems(ok), [])

    def test_log_never_quotes_page_numbers(self):
        text = " ".join(L.lines("<p>1643 bets, 2210 picks</p><details><summary>All 1234 more</summary></details>"))
        for n in ("1643", "2210", "1234"):
            self.assertNotIn(n, text)

    def test_log_lines_name_rules_only(self):
        self.assertEqual(L.lines("<p>Fine</p>"),
                         ["Look check: sizes, folds, names, words and numbers all follow the page's rules"])
        self.assertEqual(L.lines("<p>Great!</p>")[1], "  [tone] an exclamation mark")
        nest = "<section id='record'><details><summary>A</summary><details><summary>B</summary></details></details></section>"
        self.assertIn(("folds", "a fold sits inside another fold, on Record"), L.problems(nest))
        # Dec 20 (her "Fix both"): rows that open on tap aren't folds
        rows = ("<section id='mine'><details class='more longterm'><summary>Settles after next week</summary>"
                "<details class='brow'><summary>A bet</summary><p>x</p></details></details></section>")
        self.assertEqual(L.problems(rows), [])


class DemoPage(unittest.TestCase):
    def test_demo_page_has_no_new_findings(self):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT, check=True,
                       capture_output=True)
        page = open(os.path.join(ROOT, "output", "demo.html")).read()
        self.assertEqual(set(L.problems(page)) - KNOWN, set())


if __name__ == "__main__":
    unittest.main()
