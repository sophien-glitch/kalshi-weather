"""Dec 14, on Sophie's "Build all five": the five tabs cleaned up after a Laws of UX review.
Only order, folding and labels change; no rule or number does."""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def section(page, sid):
    a = page.index(f"<section id='{sid}'")
    return page[a:page.index("</section>", a)]


class TabCleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "demo"], cwd=ROOT,
                       check=True, capture_output=True)
        cls.page = open(os.path.join(ROOT, "output", "demo.html")).read()

    # Picks
    def test_picks_has_one_help_fold(self):
        p = section(self.page, "picks")
        self.assertEqual(p.count("<summary>How this works</summary>"), 1)
        self.assertNotIn("data-pane='picks:have' hidden>Picks already", p)   # in the fold now
        self.assertIn("<b>Add 1 more</b> (or more)", p)

    def test_data_source_problem_is_at_the_bottom(self):
        p = section(self.page, "picks")
        if "Couldn't reach" in p:
            self.assertGreater(p.index("Couldn't reach"), p.index("<summary>How this works</summary>"))

    def test_day_counts_skip_zeros(self):
        p = section(self.page, "picks")
        for counts in re.findall(r"<span class='dcount'>(.*?)</h3>", p):
            for m in re.finditer(r"<span class='dc'( hidden)?>(?:<span class='\w+'>)?(\d+)", counts):
                self.assertEqual(bool(m.group(1)), m.group(2) == "0", counts)

    def test_open_card_puts_extras_under_more_detail(self):
        p = section(self.page, "picks")
        card = p[p.index("<div class='pbody'>"):]
        card = card[:card.index("</div></details>")]
        more = card.index("<summary>More detail</summary>")
        self.assertLess(card.index("App's chance"), more)
        self.assertGreater(card.index("Expected gain on $10"), more)
        self.assertGreater(card.index("Bar: the app"), more)
        self.assertNotIn("Why the app likes it", self.page)

    # Game day
    def test_gameday_sources_inside_the_fold(self):
        from kweather.gameday_page import render_gameday
        h = render_gameday({"gameday": {"bets": [{"x": 1}]}})
        self.assertLess(h.index("<summary>What these mean</summary>"), h.index("Scores and stats come from ESPN"))
        self.assertLess(h.index("Scores and stats come from ESPN"), h.index("</details>"))

    # My bets
    def test_my_bets_is_about_today(self):
        m = section(self.page, "mine")
        self.assertIn("finished today, after fees", m.lower())
        self.assertIn("Finished today", m)
        self.assertIn("See all your results in Record", m)
        self.assertNotIn("<summary>By type</summary>", m)
        self.assertNotIn("Filled dot", m)
        self.assertIn("<summary>How this works</summary>", m)

    def test_quiet_calls_have_no_colored_pill(self):
        from kweather.digest import _open_row
        r = {"ticker": "KXT", "side": "yes", "contracts": 1, "price": 0.5, "status": "open", "title": "T",
             "label": "", "followed_pick": 0, "fees": 0, "kind": "sports", "legs": None, "day": None,
             "last_at": None, "pnl": None}
        # Dec 14 redesign: only a call you'd act on shows on the row; the rest say why when opened.
        for call in (None, "even", "hold"):
            row = _open_row(r, {"KXT": {"call": call}} if call else {})
            summ = row[:row.index("</summary>")]
            self.assertNotIn("class='pill", summ)
            self.assertIn("class='callwhy'", row)
        self.assertIn("<b>Either way:</b>", _open_row(r, {"KXT": {"call": "even"}}))
        sell = _open_row(r, {"KXT": {"call": "sell"}})
        self.assertIn("pill pwon", sell[:sell.index("</summary>")])

    # Combos
    def test_combos_build_first_and_held_ones_on_my_bets(self):
        c = section(self.page, "combos")
        self.assertNotIn("<div class='lbl'>Yours", c)
        self.assertIn("Build your own", c)
        self.assertIn("<ul class='muted lims'>", c)

    # Record
    def test_record_has_four_parts_and_behind_the_scenes(self):
        r = section(self.page, "record")
        order = ["How you're doing", "<b>What to trust</b>", "Latest results", "<b>Still waiting · ",
                 "<b>Behind the scenes</b>"]
        idx = [r.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        behind = r[r.index("<b>Behind the scenes</b>"):]
        for x in ("<b>Practice tests · ", "<b>Is the math honest?</b>", "<b>Experiments</b>"):
            self.assertIn(x, behind)

    def test_record_holds_all_your_results(self):
        r = section(self.page, "record")
        self.assertIn("came out ahead", r[:r.index("<b>What to trust</b>")])
        self.assertIn("<b>Every finished bet · ", r)
        self.assertIn("<summary>By type</summary>", r)

    def test_latest_results_show_five(self):
        r = section(self.page, "record")
        a = r.index("<div class='lbl'>Latest results</div>")
        self.assertLessEqual(r[a:].split("</div><details", 1)[0].count("<div class='vrow'>"), 5)


if __name__ == "__main__":
    unittest.main()
