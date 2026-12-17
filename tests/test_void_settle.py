"""Dec 17: Kalshi settles a player prop at a set price (result "scalar") when the player
doesn't play or the game is cancelled. Those picks used to sit open for weeks; now they're
graded "void", kept with what Kalshi paid, and left out of every won/lost record."""
import os
import tempfile
import unittest
from datetime import datetime, timezone

from kweather.closing import cut_stats
from kweather.config import load_config
from kweather.digest import _void_note
from kweather.learning import practice_summary
from kweather.pinnacle import PRACTICE_SCHEMA, stats as pin_stats
from kweather.props import CUT_SCHEMA
from kweather.settle import settle_pending, void_pnl
from kweather.storage import DB

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def pick(db, ticker, side, price, day="2026-11-21", stake=1, created="2026-11-21T15:00:00+00:00"):
    db.x("""INSERT INTO picks (created_at, category, ticker, event_ticker, market_date, label, side,
            prob, price, fee, ev_cents, stake) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
         (created, "props", ticker, ticker.rsplit("-", 2)[0], day, "Player 8+ rebounds", side,
          0.6, price, 0.02, 3.0, stake))


class K:
    """Kalshi: the event list leaves old settled markets out; one-by-one lookups find them."""
    def __init__(self, markets):
        self.markets = markets
        self.asked = []

    def event_markets(self, ev):
        return []

    def market(self, t):
        self.asked.append(t)
        return self.markets.get(t, {})


def scalar(t, value, why="Confirmed DNP"):
    return {"ticker": t, "event_ticker": t.rsplit("-", 2)[0], "status": "finalized", "result": "scalar",
            "settlement_value_dollars": f"{value:.4f}", "expiration_value": why}


class Void(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.cfg = load_config()

    def tearDown(self):
        self.d.cleanup()

    def test_set_price_pick_is_void_and_paid_what_kalshi_paid(self):
        t = "KXNBAREB-26NOV21PORNYK-NYKOANUNOBY8-8"
        pick(self.db, t, "no", 0.30)
        k = K({t: scalar(t, 0.24)})
        settle_pending(self.db, k, NOW, self.cfg)
        r = self.db.q("SELECT * FROM picks")[0]
        self.assertEqual(r["result"], "void")
        self.assertEqual(r["settled_value"], "Confirmed DNP")
        # No is paid 1 - 0.24 = 76c on a 30c pick, less the fee.
        self.assertAlmostEqual(r["pnl_dollars"], round(void_pnl("no", 0.30, 1, 0.24), 2))
        self.assertGreater(r["pnl_dollars"], 0.40)
        self.assertEqual(k.asked, [t])
        # Settled once: the next run doesn't ask again.
        settle_pending(self.db, k, NOW, self.cfg)
        self.assertEqual(k.asked, [t])

    def test_yes_no_found_one_by_one_settles_normally(self):
        t = "KXNBAPTS-26NOV22AAABBB-AAAP1-20"
        pick(self.db, t, "yes", 0.40, day="2026-11-22")
        k = K({t: {"ticker": t, "event_ticker": "KXNBAPTS-26NOV22AAABBB", "status": "finalized",
                   "result": "yes", "expiration_value": "24"}})
        settle_pending(self.db, k, NOW, self.cfg)
        self.assertEqual(self.db.q("SELECT result FROM picks")[0]["result"], "won")

    def test_still_closed_waits_and_today_isnt_asked(self):
        old = "KXHIGHNY-26DEC16-B40.5"
        pick(self.db, old, "no", 0.80, day="2026-12-16")
        today = "KXNBAREB-26DEC17AAABBB-AAAP1-8"
        pick(self.db, today, "no", 0.50, day="2026-12-17")
        k = K({old: {"ticker": old, "status": "closed", "result": ""}})
        settle_pending(self.db, k, NOW, self.cfg)
        self.assertEqual(k.asked, [old])
        self.assertEqual([r["result"] for r in self.db.q("SELECT result FROM picks")], [None, None])

    def test_void_left_out_of_records(self):
        t = "KXNBAREB-26NOV21PORNYK-NYKOANUNOBY8-8"
        pick(self.db, t, "no", 0.30, created=NOW.isoformat())
        pick(self.db, "KXNBAREB-26NOV21PORNYK-OTHER1-8", "no", 0.30, created=NOW.isoformat())
        self.db.x("UPDATE picks SET result='lost', pnl_dollars=-0.32 WHERE ticker LIKE '%OTHER1%'")
        settle_pending(self.db, K({t: scalar(t, 0.24)}), NOW, self.cfg)
        s = practice_summary(self.db, self.cfg, now=NOW)
        self.assertEqual(s["all"]["n"], 1)   # the lost pick only
        self.assertIn("1 practice pick is left out of every record", _void_note({"void_n": 1}))
        self.assertIn("didn't play", _void_note({"void_n": 2}))
        self.assertEqual(_void_note({"void_n": 0}), "")

    def test_practice_tables_grade_void_too(self):
        self.db.x(CUT_SCHEMA)
        self.db.x(PRACTICE_SCHEMA)
        c = "KXNBAAST-26NOV30AAABBB-AAAP1-6"
        self.db.x("""INSERT INTO cut_practice (created_at, ticker, event_ticker, market_date, label, side,
                     prob, price, fee, ev_cents, kind) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  ("x", c, "KXNBAAST-26NOV30AAABBB", "2026-11-30", "x", "no", 0.9, 0.85, 0.01, 3.0, "smaller"))
        g = "KXNFLGAME-26NOV22ARIKC-ARI"
        self.db.x("""INSERT INTO pinnacle_practice (created_at, league, ticker, event_ticker, market_date,
                     label, side, prob, books_prob, price, fee, ev_cents) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                  ("x", "NFL", g, "KXNFLGAME-26NOV22ARIKC", "2026-11-22", "x", "yes", 0.5, 0.5, 0.4, 0.02, 1.0))
        settle_pending(self.db, K({c: scalar(c, 0.5), g: scalar(g, 0.5, "Cancelled")}), NOW, self.cfg)
        self.assertEqual(self.db.q("SELECT result FROM cut_practice")[0]["result"], "void")
        self.assertEqual(self.db.q("SELECT result FROM pinnacle_practice")[0]["result"], "void")
        cs = cut_stats(self.db)[("KXNBAAST", "no")]
        self.assertEqual((cs["n"], cs["open"]), (0, 0))
        ps = pin_stats(self.db)["NFL"]
        self.assertEqual((ps["n"], ps["open"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
