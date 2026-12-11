"""Record splits your own bets by price paid: under 70c and 70c and up (Dec 11)."""
import os
import tempfile
import unittest

from kweather.bets import summary
from kweather.digest import _own_by_price, _record_mine
from kweather.storage import DB


class OwnByPrice(unittest.TestCase):
    def _summary(self, rows):
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            for k, st, pr, pnl, followed in rows:
                db.x("INSERT INTO bet_results (key, ticker, status, price, contracts, fees, pnl, "
                     "followed_pick) VALUES (?,?,?,?,?,?,?,?)",
                     (k, "KXNBAGAME-26DEC10LALBOS-LAL", st, pr, 5, 0.05, pnl, followed))
            db.commit()
            return summary(db)

    def test_split_counts_only_your_own_finished_bets(self):
        b = self._summary([("a", "lost", 0.35, -1.80, 0), ("b", "won", 0.55, 2.20, 0),
                           ("c", "won", 0.70, 1.40, 0), ("d", "lost", 0.90, -4.55, 0),
                           ("e", "won", 0.40, 2.95, 1),     # app pick: not in the split
                           ("f", "open", 0.30, None, 0)])   # not finished
        u, o = b["own_by_price"]["under70"], b["own_by_price"]["over70"]
        self.assertEqual((u["n"], u["ahead"], u["pnl"]), (2, 1, 0.4))
        self.assertEqual((o["n"], o["ahead"], o["pnl"]), (2, 1, -3.15))
        self.assertEqual(u["n"] + o["n"], b["own"]["n"])
        html = _own_by_price(b)
        self.assertIn("Under 70¢ (1 of 2 came out ahead)", html)
        self.assertIn("70¢ and up (1 of 2 came out ahead)", html)
        self.assertIn("Your own bets by price paid", html)

    def test_record_card_shows_it_under_your_own_bets(self):
        b = self._summary([("a", "lost", 0.35, -1.80, 0), ("c", "won", 0.80, 0.70, 0)])
        g = {"bets": b, "finished_picks": [{"ticker": "X", "side": "yes"}], "mine": {}}
        html = _record_mine(g, {})
        self.assertLess(html.index("Your own bets ("), html.index("by price paid"))
        self.assertNotIn("Under 70¢", _own_by_price({"own_by_price": {}}))


if __name__ == "__main__":
    unittest.main()
