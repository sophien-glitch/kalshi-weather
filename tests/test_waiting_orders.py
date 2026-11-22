import unittest

from kweather.bets import save_orders
from kweather.digest import render_orders
from kweather.storage import DB


class Acct:
    def resting_orders(self):
        mason = {"ticker": "KXNFLRECYDS-26NOV22MINSF-MINJMASON27-15", "side": "no", "action": "buy",
                 "remaining_count_fp": "1.00", "no_price_dollars": "0.8000", "yes_price_dollars": "0.2000",
                 "created_time": "2026-11-22T16:53:43Z"}
        sell = {"ticker": "KXNFLRECYDS-26NOV22PITPHI-PHIDCOOPER80-40", "side": "no", "action": "sell",
                "remaining_count_fp": "1.00", "no_price_dollars": "0.9900", "yes_price_dollars": "0.0100"}
        return [dict(mason) for _ in range(6)] + [sell]


class Kalshi:
    def markets_by_ticker(self, tickers):
        return {
            "KXNFLRECYDS-26NOV22MINSF-MINJMASON27-15": {
                "ticker": "KXNFLRECYDS-26NOV22MINSF-MINJMASON27-15", "title": "Jordan Mason: 15+ receiving yards",
                "yes_sub_title": "Jordan Mason: 15+", "yes_bid_dollars": "0.19", "yes_ask_dollars": "0.20",
                "no_bid_dollars": "0.80", "no_ask_dollars": "0.81"},
            "KXNFLRECYDS-26NOV22PITPHI-PHIDCOOPER80-40": {
                "ticker": "KXNFLRECYDS-26NOV22PITPHI-PHIDCOOPER80-40", "title": "Darius Cooper: 40+ receiving yards",
                "yes_sub_title": "Darius Cooper: 40+", "no_bid_dollars": "0.47", "no_ask_dollars": "0.48"}}


class Res:
    def __init__(self, db):
        self.db = db

    def market(self, t):
        return None


class WaitingOrders(unittest.TestCase):
    def test_saved_and_shown(self):
        db = DB(":memory:")
        self.assertEqual(save_orders(db, Acct(), Kalshi(), Res(db), "2026-11-22T19:00:00"), 7)
        rows = db.q("SELECT * FROM waiting_orders")
        self.assertEqual(len(rows), 7)
        html = render_orders(rows)
        self.assertIn("could still spend <b>$4.80</b>", html)
        self.assertIn("6 copies of the same order", html)
        self.assertIn("Sellers want 81¢ now", html)
        self.assertIn("Jordan Mason: 15+ receiving yards", html)
        self.assertIn("1 sell order on bets you hold", html)
        self.assertIn("buyers pay 47¢ now", html)

    def test_nothing_waiting(self):
        self.assertEqual(render_orders([]), "")


if __name__ == "__main__":
    unittest.main()
