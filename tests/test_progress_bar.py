"""Dec 16 (her ask): a bar on each kind in Record > Practice that fills when there's enough to
judge under her rule (100 finished picks and 3 weeks tracked), on whichever part is further
behind; the How it went lately table with clear headers, "won X of N" and green or red money;
and one color rule for every practice gain or loss."""
import re
import unittest

from kweather.config import load_config
from kweather.digest import (_bar_html, _gl, _need_words, _prac_money, _verdict_line, render_come_back,
                             render_lately)
from kweather.learning import bar_fill, rule_label


def st(n, won, avg, days, label=None, name="Kind", live=False):
    pnl = avg * n / 100
    d = {"n": n, "won": won, "pnl": pnl, "avg_cents": avg, "days": days, "name": name,
         "price_cents": 80.0}
    d["label"] = label or rule_label(d, live, days)
    return d


class Fill(unittest.TestCase):
    def test_follows_the_part_further_behind(self):
        self.assertAlmostEqual(bar_fill(95, 21), 0.95)
        self.assertAlmostEqual(bar_fill(31, 10), 0.31)
        self.assertAlmostEqual(bar_fill(100, 10), 10 / 21)
        self.assertEqual(bar_fill(247, 21), 1.0)
        self.assertEqual(bar_fill(0, 0), 0.0)

    def test_label_waits_for_three_weeks_too(self):
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, False, 12), "Too new to judge")
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, False, 21), "Your call")
        self.assertEqual(rule_label({"n": 150, "pnl": -3.0}, True, 21), "Your call")
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, True, 21), "Ahead")


class Words(unittest.TestCase):
    def test_bar_text(self):
        self.assertIn("31 of 100 picks · 10 of 21 days", _bar_html(31, 10))
        self.assertIn("aria-valuenow='31'", _bar_html(31, 10))
        full = _bar_html(247, 21)
        self.assertIn("Enough to judge · 247 picks · 21 of 21 days", full)
        self.assertIn("pbw full", full)
        self.assertIn("100 of 100 picks · 12 of 21 days", _bar_html(140, 12))

    def test_need_words(self):
        self.assertEqual(_need_words(95, 21), "5 more finished picks, then it's judged.")
        self.assertEqual(_need_words(31, 10), "Needs 69 more picks and 11 more days.")
        self.assertEqual(_need_words(120, 18), "3 more days, then it's judged.")
        self.assertEqual(_need_words(99, 20), "Needs 1 more pick and 1 more day.")

    def test_verdicts(self):
        v = _verdict_line(st(247, 207, 0.4, 21), False)
        self.assertIn("Ahead by 0.4¢ a share, close to even. That meets your rule", v)
        self.assertIn("prsub won", v)
        v = _verdict_line(st(172, 135, -0.5, 21), False)
        self.assertIn("Behind by 0.5¢ a share, close to even, so it stays practice.", v)
        self.assertIn("prsub lost", v)
        v = _verdict_line(st(261, 232, 6.6, 21, live=True), True, "2 shares")
        self.assertIn("Ahead by 6.6¢ a share, so it stays on Bet now.", v)
        v = _verdict_line(st(7, 3, 26.2, 12, live=True), True, "1 share")
        self.assertIn("Stays at 1 share. Needs 93 more picks and 9 more days.", v)
        v = _verdict_line(st(95, 76, 0.0, 21), False)
        self.assertIn("Even so far. 5 more finished picks", v)
        v = _verdict_line(st(110, 70, -2.0, 21, live=True), True, "1 share")
        self.assertIn("Behind by 2.0¢ a share. Your rule says practice", v)

    def test_colors(self):
        self.assertEqual(_gl(1.2), "won")
        self.assertEqual(_gl(-0.47), "lost")
        self.assertEqual(_gl(0.001), "muted")
        self.assertIn("class='lost'>−$3.51", _prac_money(-3.51))


class ComeBackOrder(unittest.TestCase):
    def test_your_call_first_then_nearest_full(self):
        groups = {k: dict(v, name=k) for k, v in {
            "Far ahead": st(30, 27, 4.5, 12), "Nearly there": st(95, 78, 1.2, 21),
            "Threes": st(247, 207, 0.4, 21), "Behind one": st(172, 135, -0.5, 21),
            "Behind so far": st(91, 64, -0.8, 12)}.items()}
        g = {"practice_sum": {"groups": groups}, "waiting": []}
        html = render_come_back(g, load_config(), "2026-12-16")
        order = re.findall(r"<span class='prt'>([^<]+)</span>", html)
        self.assertEqual(order[:5], ["Threes", "Nearly there", "Far ahead", "Behind so far", "Behind one"])
        self.assertEqual(html.count("class='pbar'"), 5)
        self.assertNotIn("picks to go", html)


class Lately(unittest.TestCase):
    def g(self, week_from="2026-12-08", last="2026-12-14"):
        def s(n, won, pnl, price=86.7):
            return {"n": n, "won": won, "pnl": pnl, "price_cents": price}
        lat = {"NBA rebounds Yes": {"last": s(5, 4, -0.47), "week": s(116, 98, -3.51)},
               "NBA threes Yes": {"last": s(24, 19, 1.01), "week": s(112, 95, 1.47, 82.6)},
               "Weather": {"last": {"n": 0, "won": 0, "pnl": 0.0}, "week": s(42, 16, -3.10, 43.8)},
               "__live__": {"last": s(57, 50, 3.47), "week": s(173, 149, 9.65)}}
        return {"practice_sum": {"lately": lat, "last_day": last, "week_from": week_from},
                "totals": {"n": 0}, "results": [], "waiting": []}

    def test_headers_cells_and_colors(self):
        html = render_lately(self.g(), load_config(), "2026-12-15")
        self.assertIn("<th>Kind</th><th>Last full day<br>Mon, Dec 14</th><th>Last 7 days<br>Dec 8 to 14</th>", html)
        self.assertIn("<small>won 4 of 5</small><b class='lost'>−$0.47</b>", html)
        self.assertIn("<small>won 95 of 112</small><b class='won'>+$1.47</b>", html)
        self.assertIn("<td class='muted'>–</td>", html)
        self.assertIn("today's picks show here tomorrow", html)
        self.assertNotIn("class='prac'", html)

    def test_why_winning_most_can_lose(self):
        html = render_lately(self.g(), load_config(), "2026-12-15")
        self.assertIn("NBA rebounds Yes won 98 of 116 in the last 7 days but lost $3.51. Those picks cost about "
                      "87¢ a share, so each win made about 13¢ and each loss cost about 87¢, before the fee. "
                      "The 18 losses outweighed the 98 wins.", html)

    def test_span_across_months(self):
        html = render_lately(self.g("2026-11-28", "2026-12-04"), load_config(), "2026-12-05")
        self.assertIn("Last 7 days<br>Nov 28 to Dec 4", html)


if __name__ == "__main__":
    unittest.main()
