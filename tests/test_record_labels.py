"""Dec 7: Record labels go by money after fees, and the Yes props row is split into the parts
on Bet now and the hidden rest."""
import unittest

from kweather.digest import render_cut_practice

CFG = {"picks": {"hidden_kinds": ["props-yes", "weather"],
                 "cut_practice": {"enabled": True, "min_picks": 30, "min_days": 14},
                 "shown_series": {"props-yes": {"KXNBAPTS": 0, "KXNBA3PT": 0.75}}},
       "props": {"leagues": [{"name": "NBA", "kalshi_series": {"KXNBAPTS": "points", "KXNBA3PT": "threes",
                                                               "KXNBAREB": "rebounds"}}]}}


class Labels(unittest.TestCase):
    def test_label_goes_by_money_not_win_rate(self):
        # Wins as often as it needs to (82% vs 82%) but is down after fees: Behind.
        d = {"name": "NBA rebounds", "n": 117, "won": 96, "win_rate": 0.8205, "break_even": 0.82,
             "pnl": -0.35, "open": 6, "first": "2026-11-20", "last": "2026-12-14"}
        html = render_cut_practice({"cut": {("NBA rebounds", "no"): d}, "cut_back": set()}, CFG)
        self.assertIn(">Behind<", html)
        # Dec 16: under 3 weeks it's too new to judge, whatever the count (the label key's meaning).
        short = render_cut_practice({"cut": {("NBA rebounds", "no"): dict(d, first="2026-12-01")},
                                     "cut_back": set()}, CFG)
        self.assertIn(">Too new to judge<", short)
        self.assertNotIn("Beating its price", html)
        self.assertIn("<b class='lost'>−$0.35</b> total", html)   # Dec 16: red like the rest of Record
        self.assertNotIn("a share in all", html)


if __name__ == "__main__":
    unittest.main()
