"""Dec 26: open bets lost their sell price. Grading looked a market up twice (its result first,
then the row), and the second look got the saved copy, which has no prices."""
import tempfile
import unittest

from kweather.bets import Resolver, account_bets
from tests.test_bets import NOW, FakeAccount, demo_setup
from tests.test_dec26_keep_settled import fill

T = "KXNBAPTS-26DEC26PHXDAL-DALCFLAGG32-20"


class K:
    def __init__(self):
        self.calls = 0

    def market(self, t):
        self.calls += 1
        return {"ticker": t, "event_ticker": "KXNBAPTS-26DEC26PHXDAL", "status": "active", "result": "",
                "title": "Cooper Flagg: 20+ points", "yes_sub_title": "20+", "strike_type": "greater",
                "floor_strike": 19.5, "yes_bid_dollars": "0.8700", "yes_ask_dollars": "0.8900",
                "no_bid_dollars": "0.1100", "no_ask_dollars": "0.1300"}

    def event_markets(self, e):
        return []

    def series(self, s):
        return {}


class OpenSellPrice(unittest.TestCase):
    def _rows(self, side):
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, _ = demo_setup(d)
            k = K()
            res = Resolver(db, k, NOW.isoformat())
            acct = FakeAccount([], [fill(T, side, 2, 0.88 if side == "yes" else 0.12, 0.02, NOW.isoformat())])
            return account_bets(acct, res, cities, NOW, 120), k

    def test_every_open_bet_with_a_buyer_has_a_sell_price(self):
        rows, k = self._rows("yes")
        open_rows = [r for r in rows if r["status"] == "open"]
        self.assertEqual(len(open_rows), 1)
        self.assertEqual(open_rows[0]["bid_now"], 0.87)
        self.assertEqual(k.calls, 1)   # one read from Kalshi per market per run

    def test_no_side_too(self):
        rows, _ = self._rows("no")
        self.assertEqual([r["bid_now"] for r in rows if r["status"] == "open"], [0.11])


if __name__ == "__main__":
    unittest.main()
