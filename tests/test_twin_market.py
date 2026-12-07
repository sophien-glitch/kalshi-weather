"""Dec 6: her Yes bets went on Kalshi's twin prop markets (KXNBAPTSPROT-...) so the picks
(KXNBAPTS-...) stayed on Bet now. A bet on the twin now counts as the pick."""
import unittest

from kweather.kinds import same_market
from kweather.digest import _have, my_positions
from kweather.storage import DB


class TwinMarket(unittest.TestCase):
    def test_same_market(self):
        self.assertEqual(same_market("KXNBAPTSPROT-26DEC06SACDEN-DENJMURRAY27-15"),
                         "KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-15")
        self.assertEqual(same_market("KXNBAASTPROT-26DEC06X-Y-4"), "KXNBAAST-26DEC06X-Y-4")
        self.assertEqual(same_market("KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-15"),
                         "KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-15")
        self.assertEqual(same_market("KXNBAGAME-26DEC06LALOKC-OKC"), "KXNBAGAME-26DEC06LALOKC-OKC")
        self.assertEqual(same_market(None), "")

    def test_pick_moves_to_you_have(self):
        db = DB(":memory:")
        db.x("""INSERT INTO bet_results (key, source, ticker, side, price, contracts, status)
                VALUES ('a', 'account', 'KXNBAPTSPROT-26DEC06SACDEN-DENJMURRAY27-15', 'yes', 0.9, 2, 'open')""")
        mine = my_positions(db)
        pick = {"ticker": "KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-15", "side": "yes"}
        self.assertTrue(_have(mine, pick))
        self.assertFalse(_have(mine, {"ticker": "KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-15", "side": "no"}))
        # another line on the same player counts as held at another line
        self.assertTrue(_have(mine, {"ticker": "KXNBAPTS-26DEC06SACDEN-DENJMURRAY27-10", "side": "yes"}))


if __name__ == "__main__":
    unittest.main()
