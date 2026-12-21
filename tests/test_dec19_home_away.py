"""Dec 19 (her yes): NBA points No, home vs away, on its own Record row."""
import html
import unittest

from kweather import home_away as ha
from kweather.digest import render_home_away
from kweather.storage import DB


def pick(db, ticker, result, pnl, side="no", day="2026-12-10"):
    db.x("""INSERT INTO picks (created_at, category, ticker, market_date, label, side, prob, price, fee, ev_cents,
            stake, result, pnl_dollars) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         ("2026-12-10T15:00:00", "props", ticker, day, "x", side, 0.8, 0.75, 0.02, 3, 1, result, pnl))


class HomeAway(unittest.TestCase):
    def test_where(self):
        self.assertEqual(ha.where("KXNBAPTS-26DEC19ATLNYK-NYKJBRUNSON11-10"), "home")
        self.assertEqual(ha.where("KXNBAPTS-26DEC19ATLNYK-ATLTYOUNG11-25"), "away")
        self.assertIsNone(ha.where("KXNBAPTS-26DEC19"))

    def test_counts_and_row(self):
        db = DB(":memory:")
        pick(db, "KXNBAPTS-26DEC10ATLNYK-NYKJBRUNSON11-30", "won", 0.23)
        pick(db, "KXNBAPTS-26DEC10ATLNYK-ATLTYOUNG11-30", "lost", -0.77)
        pick(db, "KXNBAPTS-26DEC10ATLNYK-ATLJJOHNSON1-20", None, None)
        pick(db, "KXNBAPTS-26DEC10ATLNYK-NYKKTOWNS32-30", "won", 0.23, side="yes")      # Yes: not counted
        pick(db, "KXNBAPTS-26NOV10ATLNYK-NYKKTOWNS32-30", "won", 0.23, day="2026-11-10")  # before Nov 20
        d = ha.stats(db)
        self.assertEqual((d["home"]["n"], d["home"]["won"], d["home"]["pnl"]), (1, 1, 0.23))
        self.assertEqual((d["away"]["n"], d["away"]["pnl"], d["away"]["open"]), (1, -0.77, 1))
        w = html.unescape(render_home_away({"homeaway": d}, {}))
        self.assertIn(ha.NAME, w)
        self.assertIn("Player's team at home", w)
        self.assertIn("1 of 100 finished", w)
        self.assertIn("won 1 where the app expected 1", w)
        self.assertIn("+$0.23 total · +23.0¢ a share", w)   # Dec 21: dollars first
        self.assertIn("Still collecting", w)


if __name__ == "__main__":
    unittest.main()
