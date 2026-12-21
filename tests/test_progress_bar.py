"""Dec 16 (her ask): a bar on each kind in Record > Practice that fills when there's enough to
judge under her rule (100 finished picks and 3 weeks tracked), on whichever part is further
behind; the How it went lately table with clear headers, "won X of N" and green or red money;
and one color rule for every practice gain or loss."""
import re
import unittest

from kweather.config import load_config
from datetime import datetime, timedelta, timezone

from kweather.digest import (_gl, _kind_group, _pace_line, _prac_money, _two_bars, _verdict2, render_come_back,
                             render_lately)
from kweather.learning import bar_fill, pace, rule_label
from kweather.page_check import text_problems


def st(n, won, avg, days, label=None, name="Kind", live=False, add7=0, drop1=0, drop7=0, nxt=None, level=None):
    pnl = avg * n / 100
    d = {"n": n, "won": won, "pnl": pnl, "avg_cents": avg, "days": days, "name": name,
         "price_cents": 80.0, "add7": add7, "drop1": drop1, "drop7": drop7,
         "next": n - drop7 + add7 if nxt is None else nxt, "level": add7 * 3 if level is None else level}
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
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, False, 12), "Still collecting")
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, False, 21), "Can come back")
        self.assertEqual(rule_label({"n": 150, "pnl": -3.0}, True, 21), "Losing: move to practice?")
        self.assertEqual(rule_label({"n": 150, "pnl": 3.0}, True, 21), "Ahead")


class Pace(unittest.TestCase):
    def test_counts(self):
        now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

        def made(days_ago):
            return {"created_at": (now - timedelta(days=days_ago)).isoformat(timespec="seconds")}
        rows = [made(20.5), made(19), made(14.5), made(10), made(3), made(1)]
        p = pace(rows, now)
        self.assertEqual(p["add7"], 2)       # made in the last 7 days
        self.assertEqual(p["drop1"], 1)      # leaves the 3 weeks by this time tomorrow
        self.assertEqual(p["drop7"], 3)      # leaves over the next 7 days
        self.assertEqual(p["next"], 6 - 3 + 2)
        self.assertEqual(p["level"], 6)


class Words(unittest.TestCase):
    def test_two_bars(self):
        h = _two_bars(st(91, 64, -0.8, 13))
        self.assertIn("<span class='bl'>Picks</span>", h)
        self.assertIn("aria-valuenow='91'", h)
        self.assertIn("91 of 100", h)
        self.assertIn("13 of 21", h)
        self.assertIn("aria-valuenow='62'", h)
        self.assertIn("−$0.73 so far", h)                     # Dec 21: dollars lead
        self.assertIn("aria-label='not ahead after fees'", h)
        h = _two_bars(st(254, 213, 0.6, 21))
        self.assertIn("254, needs 100", h)
        self.assertIn("+$1.52<", h)                           # judged: no "so far"
        self.assertEqual(h.count("aria-label='met'"), 2)
        self.assertIn("aria-label='ahead after fees'", h)
        h = _two_bars(st(0, 0, 0.0, 0))
        self.assertIn("no finished picks yet", h)

    def test_pace_line(self):
        s = st(99, 80, 0.7, 21, add7=51, drop1=1, drop7=25)
        self.assertIn("Last 7 days: 51 came in. Leaving: 1 by tomorrow, 25 in the next 7 days. In a week: about 125.",
                      _pace_line(s))
        s = st(33, 30, 12.5, 11, add7=18)
        self.assertIn("Leaving: none by tomorrow, none in the next 7 days. In a week: about 51. Levels off near 54.",
                      _pace_line(s, level=True))

    def test_groups(self):
        self.assertEqual(_kind_group(st(254, 213, 0.6, 21)), "call")
        self.assertEqual(_kind_group(st(172, 135, -0.5, 21)), "behind")
        self.assertEqual(_kind_group(st(99, 80, 0.7, 21, add7=51, drop7=25)), "close")
        self.assertEqual(_kind_group(st(91, 64, -0.8, 13, add7=38, drop7=1)), "close")
        self.assertEqual(_kind_group(st(60, 23, -4.7, 21, add7=16, drop7=27)), "short")
        self.assertEqual(_kind_group(st(167, 146, 6.8, 21, live=True, add7=36, drop7=109)), "ahead")
        self.assertEqual(_kind_group(st(120, 90, 1.0, 15, add7=0)), "close")   # has 100, waits on days

    def test_verdicts(self):
        v = _verdict2(st(254, 213, 0.6, 21), "call", False, "2026-12-16")
        self.assertIn("Ahead by 0.6¢ a share, close to even. It stays practice until you say.", v)
        v = _verdict2(st(172, 135, -0.5, 21), "behind", False, "2026-12-16")
        self.assertIn("Behind by 0.5¢ a share, close to even, so it stays practice.", v)
        v = _verdict2(st(99, 80, 0.7, 21, drop1=1), "close", False, "2026-12-16")
        self.assertIn("Needs 1 more finished pick, and 1 leaves by tomorrow.", v)
        v = _verdict2(st(91, 64, -0.8, 13), "close", False, "2026-12-16")
        self.assertIn("Needs 9 more finished picks. 3 weeks of tracking on Dec 24.", v)
        v = _verdict2(st(60, 23, -4.7, 21, add7=16, drop7=27), "short", False, "2026-12-16")
        self.assertIn("Shrinking: more leave than come in.", v)
        v = _verdict2(st(33, 30, 12.5, 11, add7=18), "short", False, "2026-12-16")
        self.assertIn("Growing, but too slowly to reach 100 in 3 weeks.", v)
        v = _verdict2(st(167, 146, 6.8, 21, live=True, add7=36, drop7=109), "ahead", True, "2026-12-16", "1 share")
        self.assertIn("Ahead by 6.8¢ a share, so it stays on Bet now. If next week is like last week, it drops "
                      "under 100 and reads Still collecting again.", v)
        v = _verdict2(st(7, 3, 26.2, 12, live=True), "short", True, "2026-12-16", "1 share")
        self.assertIn("Stays at 1 share. Holding steady, under 100.", v)
        v = _verdict2(st(0, 0, 0.0, 0, live=True), "short", True, "2026-12-16", "1 share")
        self.assertIn("Stays at 1 share. Waiting for its first finished pick.", v)
        self.assertEqual(_pace_line(st(0, 0, 0.0, 0)), "")
        v = _verdict2(st(110, 70, -2.0, 21, live=True), "call", True, "2026-12-16", "1 share")
        self.assertIn("Behind by 2.0¢ a share. Your rule says practice", v)

    def test_colors(self):
        self.assertEqual(_gl(1.2), "won")
        self.assertEqual(_gl(-0.47), "lost")
        self.assertEqual(_gl(0.001), "muted")
        self.assertIn("class='lost'>−$3.51", _prac_money(-3.51))


class ComeBackGroups(unittest.TestCase):
    def html(self):
        groups = {k: dict(v, name=k) for k, v in {
            "Far ahead": st(30, 27, 4.5, 12, add7=23), "Nearly there": st(95, 78, 1.2, 21, add7=57, drop1=1, drop7=1),
            "Threes": st(254, 213, 0.6, 21, add7=114), "Behind one": st(172, 135, -0.5, 21),
            "Behind more": st(198, 92, -7.4, 21), "Paused": st(91, 64, -0.8, 13, add7=38, drop7=1),
            "Shrinking": st(60, 23, -4.7, 21, add7=16, drop7=27)}.items()}
        g = {"practice_sum": {"groups": groups}, "waiting": []}
        return render_come_back(g, {**load_config()}, "2026-12-16")

    def test_every_kind_shows_under_a_heading(self):
        html = self.html()
        order = re.findall(r"<span class='prt'>([^<]+)</span>", html)
        self.assertEqual(order[:7], ["Threes", "Nearly there", "Paused", "Shrinking", "Far ahead", "Behind one",
                                     "Behind more"])
        heads = re.findall(r"<div class='ghead'>([^<]+)</div>", html)
        self.assertEqual(heads, ["Can come back · 1", "On pace for a verdict · 2",
                                 "Not enough coming in to reach 100 · 2", "Judged: behind, stays practice · 2"])
        self.assertNotIn("more kinds</summary>", html)
        self.assertEqual(html.count("class='pbar'"), 14)
        self.assertNotIn("Enough to judge", html)

    def test_page_check_counts(self):
        html = self.html()
        self.assertEqual([p for p in text_problems(html) if "Practice group" in p], [])
        bad = html.replace("data-n='2'", "data-n='3'", 1)
        self.assertTrue([p for p in text_problems(bad) if "Practice group" in p])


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
