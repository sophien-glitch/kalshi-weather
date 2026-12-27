"""Dec 27 (her "Yes" to the weekly design check): six fixes and the tab check. None of them changes
a pick or a share count."""
import os
import re
import tempfile
import unittest
from datetime import date

from kweather import digest, page_check
from kweather.config import load_config
from kweather.look_check import problems as look_problems

CFG = load_config()
TODAY = date(2026, 12, 27)


def grp(name, label, n, won, avg):
    return {"name": name, "label": label, "n": n, "won": won, "avg_cents": avg, "pnl": avg * n / 100,
            "days": 21, "need_days": 21, "span": "3w", "first": "2026-12-01", "add7": 30, "next": n, "level": n}


def g_of(*groups):
    return {"run": {"started_at": "2026-12-27T16:34:00+00:00"},
            "practice_sum": {"groups": {x["name"]: x for x in groups}}}


GROUPS = (grp("NBA threes Yes", "Can come back", 343, 300, 0.9), grp("NBA assists Yes", "Behind", 180, 120, -2.0),
          grp("Weather", "Still collecting", 40, 20, -1.0))


def page(g, picks_rows=None, come_back=None, reflect="NBA threes Yes"):
    picks = (picks_rows if picks_rows is not None else digest._practice_rows(g, CFG))
    lines = come_back if come_back is not None else "".join(
        f"<p class='warnline'><b>{lab}</b>: {line}</p>" for lab, line in digest._your_call_lines(g, CFG))
    return ("<section id='picks'><h2>Picks</h2><details class='more'><summary>How this works</summary>"
            + picks + lines + "</details></section>"
            + f"<section id='reflect'><h2>Reflect</h2><p>{reflect}</p></section>"
            + "<section id='record'><h2>Record</h2>" + digest.render_come_back(g, CFG, TODAY) + "</section>")


class TabCheck(unittest.TestCase):
    def test_same_page_agrees(self):
        self.assertEqual(page_check.tab_problems(page(g_of(*GROUPS))), [])

    def test_fails_when_picks_label_differs(self):
        g = g_of(*GROUPS)
        rows = digest._practice_rows(g, CFG).replace(
            "<span class='pkn'>NBA assists Yes</span><span class='pkl'>Behind</span>",
            "<span class='pkn'>NBA assists Yes</span><span class='pkl'>Still collecting</span>")
        p = page_check.tab_problems(page(g, picks_rows=rows))
        self.assertIn("NBA assists Yes: Picks says Still collecting, Record says Behind", p)

    def test_fails_when_a_count_differs(self):
        g = g_of(*GROUPS)
        line = ("<p class='warnline'><b>Can come back</b>: NBA threes Yes is ahead after fees over the last 3 weeks "
                "(won 306 of 360 · +0.2¢ a share). It stays practice only until you say.</p>")
        p = page_check.tab_problems(page(g, come_back=line))
        self.assertIn("NBA threes Yes: Picks says won 306 of 360, Record says won 300 of 343", p)

    def test_fails_when_reflect_leaves_a_kind_out(self):
        p = page_check.tab_problems(page(g_of(*GROUPS), reflect="Nothing changed."))
        self.assertIn("NBA threes Yes reads Can come back on Record but Reflect doesn't name it", p)
        self.assertEqual(page_check.tab_problems(page(g_of(*GROUPS), reflect="Nothing to compare yet: none.")), [])

    def test_fails_when_a_kind_is_missing_from_picks(self):
        g = g_of(*GROUPS)
        rows = digest._practice_rows(g_of(*GROUPS[:2]), CFG)
        self.assertIn("Weather has a practice row on Record but isn't in the Picks list",
                      page_check.tab_problems(page(g, picks_rows=rows)))

    def test_hold_file_stops_publishing_and_clears(self):
        d = tempfile.mkdtemp()
        bad = page(g_of(*GROUPS), reflect="Nothing changed.")
        lines = page_check.hold_if_disagree(bad, d)
        self.assertTrue(os.path.exists(os.path.join(d, "HOLD")))
        self.assertTrue(lines[0].startswith("Tab check found problems"))
        self.assertNotIn("300", " ".join(lines))          # names kinds, never counts
        page_check.hold_if_disagree(page(g_of(*GROUPS)), d)
        self.assertFalse(os.path.exists(os.path.join(d, "HOLD")))

    def test_workflow_skips_publish_on_hold(self):
        wf = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "kalshi.yml")).read()
        self.assertIn("if [ -f output/HOLD ]", wf)
        i = wf.index("if [ -f output/HOLD ]")
        self.assertLess(i, wf.index("pages deploy output"))


class PracticeList(unittest.TestCase):
    def test_rows_named_and_labelled_as_record(self):
        h = digest._practice_rows(g_of(*GROUPS), CFG)
        names = re.findall(r"<span class='pkn'>(.*?)</span><span class='pkl'>(.*?)</span>", h)
        self.assertEqual(names[:3], [("NBA threes Yes", "Can come back"), ("Weather", "Still collecting"),
                                     ("NBA assists Yes", "Behind")])
        self.assertIn("Practice only: logged and graded at 1 share, nothing to buy", h)
        self.assertIn("Labels as of 11:34 AM.", h)
        self.assertIn("Counted somewhere else", h)
        self.assertNotIn("Counted inside another row", h)

    def test_counted_somewhere_else(self):
        h = digest._practice_rows(g_of(*GROUPS), CFG)
        self.assertIn("NFL receptions No at 70¢ or more</span><span class='pkl'>in NFL yards and catches No", h)
        self.assertIn("No props read before a key teammate was ruled out", h)
        self.assertIn("Game spreads and totals</span><span class='pkl'>its own test, starts Dec 28", h)
        g = g_of(*GROUPS)
        g["run"] = {"started_at": "2026-12-29T16:34:00+00:00"}
        self.assertIn("its own test, since Dec 28", digest._practice_rows(g, CFG))

    def test_stopped_kind_shows_its_day(self):
        g = g_of(grp("Props bet No at 40 to 60¢", "Behind", 261, 150, -7.2))
        self.assertIn("<span class='pkn'>Props bet No at 40 to 60¢</span><span class='pkl'>Stopped Dec 24</span>",
                      digest._practice_rows(g, CFG))

    def test_old_paragraphs_gone(self):
        self.assertFalse(hasattr(digest, "_coin_flip_note"))
        self.assertFalse(hasattr(digest, "_practice_list"))


class Wording(unittest.TestCase):
    def test_thin_market(self):
        base = {"side": "no", "k_yes_ask": 0.11, "k_no_ask": 0.9, "k_no_bid": 0.89, "price": 0.9}
        self.assertIn("no shares have traded yet", digest.thin_market(dict(base, k_volume=0), CFG))
        self.assertIn("only 1 share has traded", digest.thin_market(dict(base, k_volume=1), CFG))
        self.assertIn("only 42 shares have traded", digest.thin_market(dict(base, k_volume=42), CFG))

    def test_skipped_reason_names_the_fee(self):
        p = {"prob": 0.87, "price": 0.86, "ev_cents": -0.4, "contracts_available": 100}
        flag, line = digest.earlier_status(p, CFG)
        self.assertIn("The app now gives it 87% at Kalshi's 86¢. With Kalshi's 1¢ fee that costs 87¢, "
                      "so it no longer beats the price.", line)

    def test_live_reason_names_the_fee(self):
        self.assertIn("With Kalshi’s '+f1+'¢ fee that costs", digest.LIVE_JS)

    def test_money_has_commas(self):
        self.assertEqual(digest._money(2276.68), "+$2,276.68")
        self.assertIn("replace(/\\B(?=(\\d{3})+(?!\\d))/g,',')", digest.LIVE_JS)
        bad = "<section id='record'><h2>Record</h2><p>All bets added together come to $2276.68.</p></section>"
        self.assertTrue(any(k == "numbers" and "money of $1,000" in w for k, w in look_problems(bad)))
        ok = bad.replace("$2276.68", "$2,276.68")
        self.assertFalse(any("money of $1,000" in w for _, w in look_problems(ok)))

    def test_record_link_wording(self):
        src = open(digest.__file__).read()
        self.assertIn("Every finished bet is on Record, this week and all time.", src)
        self.assertNotIn("See all your results in Record", src)


class ReflectChanges(unittest.TestCase):
    def test_days_words(self):
        self.assertEqual(digest._days_words(date(2026, 12, 26), date(2026, 12, 27)), "Dec 26 and 27")
        self.assertEqual(digest._days_words(date(2026, 12, 21), date(2026, 12, 25)), "Dec 21 to 25")
        self.assertEqual(digest._days_words(date(2026, 12, 31), date(2027, 1, 1)), "Dec 31 and Jan 1")
        self.assertEqual(digest._days_words(date(2026, 12, 27), date(2026, 12, 27)), "Dec 27")


if __name__ == "__main__":
    unittest.main()
