"""Dec 7: Record labels go by money after fees, and the Yes props row is split into the parts
on Bet now and the hidden rest."""
import unittest

from kweather.digest import render_cut_practice, render_report_card

CFG = {"picks": {"hidden_kinds": ["props-yes", "weather"],
                 "cut_practice": {"enabled": True, "min_picks": 30, "min_days": 14},
                 "shown_series": {"props-yes": {"KXNBAPTS": 0, "KXNBA3PT": 0.75}}},
       "props": {"leagues": [{"name": "NBA", "kalshi_series": {"KXNBAPTS": "points", "KXNBA3PT": "threes",
                                                               "KXNBAREB": "rebounds"}}]}}


def yp(ticker, price, result, pnl):
    return {"ticker": ticker, "price": price, "side": "yes", "category": "props", "tier": None,
            "result": result, "pnl_dollars": pnl}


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

    def test_yes_props_row_split_into_live_and_hidden(self):
        g = {"by_kind": [{"kind": "props-yes", "n": 5, "w": 3, "pnl": 0.5}],
             "yes_props": [yp("KXNBAPTS-26DEC06A-X-20", 0.6, "won", 0.38),
                           yp("KXNBA3PT-26DEC06A-Y-2", 0.80, "won", 0.18),
                           yp("KXNBA3PT-26DEC06A-Z-3", 0.50, "won", 0.48),   # under 75c: hidden
                           yp("KXNBAREB-26DEC06A-W-8", 0.70, "lost", -0.72),
                           yp("KXNBAREB-26DEC06A-V-6", 0.85, "won", 0.14)]}
        html = render_report_card(g, CFG)
        self.assertIn("NBA points Yes</span><span class='prsub'>won 1 of 1, practice +$0.38", html)
        self.assertIn("NBA threes Yes at 75¢ and up</span><span class='prsub'>won 1 of 1, practice +$0.18", html)
        self.assertIn("Other Yes player props</span><span class='prsub'>won 2 of 3, practice −$0.10", html)
        self.assertEqual(html.count("On Bet now, 1 share"), 2)
        self.assertEqual(html.count("Hidden, still tracked"), 1)
        self.assertNotIn("Player props, betting Yes", html)


if __name__ == "__main__":
    unittest.main()
