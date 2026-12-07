"""Dec 7: practice-only waiting orders 2c under each prop pick, filled from Kalshi's trade history."""
import unittest
from datetime import datetime, timezone

from kweather.storage import DB
from kweather.waiting_practice import record_waiting, waiting_stats, would_fill
from kweather.digest import render_waiting_practice

CFG = {"picks": {"fee_rate": 0.07, "waiting_practice": {"enabled": True, "under_cents": 2,
                                                         "since": "2026-12-07", "max_per_run": 60}}}


class FakeKalshi:
    def __init__(self, trades):
        self.trades, self.calls = trades, []

    def _get(self, path, params=None):
        self.calls.append((path, params))
        return {"trades": self.trades.get(params["ticker"], []), "cursor": ""}


class Up:
    def __init__(self, db, kalshi, now):
        self.db, self.kalshi, self.cfg, self.now = db, kalshi, CFG, now
        self.now_iso = now.isoformat(timespec="seconds")


def trade(no, taker):
    return {"no_price_dollars": f"{no:.4f}", "yes_price_dollars": f"{1 - no:.4f}", "taker_outcome_side": taker}


class WaitingPractice(unittest.TestCase):
    def test_would_fill(self):
        self.assertEqual(would_fill([trade(0.80, "no")], "no", 0.78), (False, False))
        self.assertEqual(would_fill([trade(0.78, "no")], "no", 0.78), (True, False))
        self.assertEqual(would_fill([trade(0.77, "no")], "no", 0.78), (True, False))   # buyer on our side
        self.assertEqual(would_fill([trade(0.77, "yes")], "no", 0.78), (True, True))
        self.assertEqual(would_fill([trade(0.10, "no")], "yes", 0.88), (False, False))  # Yes at 90c
        self.assertEqual(would_fill([trade(0.13, "no")], "yes", 0.88), (True, True))    # Yes at 87c

    def setup_db(self):
        db = DB(":memory:")
        for i, (t, created) in enumerate((("KXNBAPTS-A-1", "2026-12-07T15:00:00+00:00"),
                                          ("KXNBAPTS-B-1", "2026-12-07T15:00:00+00:00"),
                                          ("KXNBAPTS-C-1", "2026-12-07T23:30:00+00:00"),
                                          ("KXNBAPTS-OLD-1", "2026-12-05T15:00:00+00:00")), 1):
            db.x("""INSERT INTO picks (id, created_at, category, ticker, side, price, stake)
                    VALUES (?, ?, 'props', ?, 'no', 0.80, 10)""", (i, created, t))
            db.x("INSERT INTO market_starts VALUES (?, ?)", (t, "2026-12-08T00:00:00Z"))
        db.x("INSERT INTO market_starts VALUES ('KXNBAPTS-LATE-1', '2026-12-09T00:00:00Z')")
        db.x("""INSERT INTO picks (id, created_at, category, ticker, side, price, stake)
                VALUES (9, '2026-12-07T15:00:00+00:00', 'props', 'KXNBAPTS-LATE-1', 'no', 0.8, 10)""")
        return db

    def test_records_started_games_once(self):
        db = self.setup_db()
        k = FakeKalshi({"KXNBAPTS-A-1": [trade(0.77, "yes")], "KXNBAPTS-B-1": [trade(0.79, "no")]})
        up = Up(db, k, datetime(2026, 12, 8, 1, tzinfo=timezone.utc))
        self.assertEqual(record_waiting(up), 3)   # A, B, C; old pick and not-started game skipped
        got = {r["ticker"]: (r["limit_price"], r["filled_any"], r["filled_through"])
               for r in db.q("SELECT * FROM waiting_practice")}
        self.assertEqual(got["KXNBAPTS-A-1"], (0.78, 1, 1))
        self.assertEqual(got["KXNBAPTS-B-1"], (0.78, 0, 0))
        self.assertEqual(got["KXNBAPTS-C-1"], (0.78, 0, 0))
        self.assertEqual(record_waiting(up), 0)
        self.assertEqual(k.calls[0][1]["min_ts"], int(datetime(2026, 12, 7, 15, tzinfo=timezone.utc).timestamp()))

    def test_stats_and_card(self):
        db = self.setup_db()
        k = FakeKalshi({"KXNBAPTS-A-1": [trade(0.77, "yes")], "KXNBAPTS-B-1": [trade(0.78, "no")]})
        record_waiting(Up(db, k, datetime(2026, 12, 8, 1, tzinfo=timezone.utc)))
        db.x("UPDATE picks SET result='won' WHERE ticker='KXNBAPTS-A-1'")
        db.x("UPDATE picks SET result='lost' WHERE ticker='KXNBAPTS-B-1'")
        d = waiting_stats(db)
        self.assertEqual(d["n"], 2)
        self.assertEqual(d["open"], 1)
        self.assertEqual(d["any"]["filled"], 2)
        self.assertEqual(d["through"]["filled"], 1)
        self.assertGreater(d["through"]["pnl"], 0.18)
        html = render_waiting_practice({"waitp": d}, CFG)
        self.assertIn("Waiting orders, practice only", html)
        self.assertIn("Filled 1 of 2", html)
        self.assertEqual(render_waiting_practice({"waitp": d}, {"picks": {}}), "")


if __name__ == "__main__":
    unittest.main()
