import json
import sqlite3
import unittest

from kweather.digest import FOLD_JS, open_bet_dates, ticker_date


class TickerDates(unittest.TestCase):
    def test_game_and_prop_tickers_give_the_game_day(self):
        self.assertEqual(ticker_date("KXNBA3PT-26NOV21BOSSAC-BOSJWALSH27-2"), "2026-11-21")
        self.assertEqual(ticker_date("KXNFLRECYDS-26NOV22NOCHI-CHISROUSH87-20"), "2026-11-22")
        self.assertIsNone(ticker_date("KXMVECROSSCATEGORY-S2026ABC-1"))
        self.assertIsNone(ticker_date(None))

    def test_open_bets_get_a_day_from_saved_market_ticker_or_combo_legs(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE bet_markets (ticker TEXT, market_date TEXT, legs_json TEXT)")
        db.execute("INSERT INTO bet_markets VALUES ('KXHIGHNY-26NOV20-B50', '2026-11-20', NULL)")
        legs = [{"market_ticker": "KXNBAGAME-26NOV21BOSSAC-BOS"}, {"market_ticker": "KXNFLGAME-26NOV23NYGPHI-PHI"}]
        db.execute("INSERT INTO bet_markets VALUES ('KXMVECROSSCATEGORY-S2026ABC-1', NULL, ?)", (json.dumps(legs),))

        class W:
            def q(self, sql, args=()):
                return db.execute(sql, args).fetchall()

        rows = [{"ticker": "KXHIGHNY-26NOV20-B50"}, {"ticker": "KXNBA3PT-26NOV21BOSSAC-BOSJWALSH27-2"},
                {"ticker": "KXMVECROSSCATEGORY-S2026ABC-1"}, {"ticker": "KXSOMETHING-ODD"}]
        got = open_bet_dates(W(), rows)
        self.assertEqual(got, {"KXHIGHNY-26NOV20-B50": "2026-11-20",
                               "KXNBA3PT-26NOV21BOSSAC-BOSJWALSH27-2": "2026-11-21",
                               "KXMVECROSSCATEGORY-S2026ABC-1": "2026-11-23"})


class Folding(unittest.TestCase):
    def test_page_script_folds_days_and_remembers(self):
        # Dec 7: each tab is its own screen, so screen titles (section>h2) no longer fold.
        for bit in ("h3.sech", ".day>h3.dayh", "kw-shut-v1", "aria-expanded"):
            self.assertIn(bit, FOLD_JS)
        self.assertNotIn("'section>h2", FOLD_JS)


if __name__ == "__main__":
    unittest.main()


def test_single_day_never_folds_and_arrows_sit_right():
    from kweather.digest import FOLD_JS, CSS
    # One day alone can't be folded: there'd be no Open all to bring it back.
    assert ".length<2)return;" in FOLD_JS
    assert "if(!h._set)return;" in FOLD_JS
    # Fold arrows sit on the right like every other fold on the page.
    assert ".fold::after{" in CSS and ".fold::before" not in CSS
