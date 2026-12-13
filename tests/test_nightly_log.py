"""Nightly log: the last day's practice results by kind, for the daily review."""
import unittest
from datetime import datetime, timezone

from kweather.hourly_practice import SCHEMA
from kweather.nightly_log import last_day
from kweather.storage import DB

CFG = {"picks": {"fee_rate": 0.07, "hourly_practice": {"enabled": True, "over_cents": 1}}}
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def add(db, ticker, cat, side, price, result, pnl, settled_at):
    db.x("""INSERT INTO picks (category, ticker, side, price, stake, result, pnl_dollars, settled_at)
            VALUES (?,?,?,?,?,?,?,?)""", (cat, ticker, side, price, 10, result, pnl, settled_at))


class NightlyLog(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")

    def test_splits_by_kind_worst_first_and_skips_older(self):
        add(self.db, "KXNBAREB-A", "props", "no", 0.80, "lost", -8.10, "2026-12-13T02:00:00+00:00")
        add(self.db, "KXNBAREB-B", "props", "no", 0.80, "won", 1.85, "2026-12-13T02:00:00+00:00")
        add(self.db, "KXNBAPTS-C", "props", "yes", 0.85, "won", 1.40, "2026-12-13T03:00:00+00:00")
        add(self.db, "KXNBAPTS-D", "props", "yes", 0.85, "lost", -8.60, "2026-12-11T03:00:00+00:00")
        lines = last_day(self.db, CFG, now=NOW)
        self.assertIn("2 of 3 won", lines[0])
        self.assertIn("(-0.48 at 1 share)", lines[0])
        self.assertTrue(lines[1].startswith("  props NO KXNBAREB: 1 of 2 won"))
        self.assertIn("misses paid 80c", lines[1])
        self.assertIn("props YES KXNBAPTS: 1 of 1 won", lines[2])
        self.assertIn("hourly weather test: no hours", lines[-1])

    def test_hourly_bands(self):
        self.db.x(SCHEMA)
        self.db.x("INSERT INTO hourly_practice (ticker, yes_price, result, close_time) VALUES (?,?,?,?)",
                  ("KXTEMPMIAH-1", 0.20, "no", "2026-12-13T05:00:00Z"))
        self.db.x("INSERT INTO hourly_practice (ticker, yes_price, result, close_time) VALUES (?,?,?,?)",
                  ("KXTEMPMIAH-2", 0.20, "no", "2026-12-10T05:00:00Z"))
        lines = last_day(self.db, CFG, now=NOW)
        self.assertIn("none settled", lines[0])
        self.assertIn("1 of 1 won", lines[1])
        self.assertIn("Yes at 15-35c: 1 of 1 won", lines[2])


if __name__ == "__main__":
    unittest.main()


class InRunLog(unittest.TestCase):
    def test_summarize_prints_it(self):
        import contextlib
        import io
        from types import SimpleNamespace
        import run
        db = DB(":memory:")
        up = SimpleNamespace(db=db, cfg=CFG, counts={}, problems=[])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run.summarize(up, None)
        self.assertIn("Last 24h of practice picks", buf.getvalue())
        self.assertNotIn("failed", buf.getvalue())
