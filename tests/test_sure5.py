"""Dec 5: one practice-only "five sure things" combo a day, graded next to the same legs as singles."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from kweather.config import load_config
from kweather.digest import render_sure5_practice
from kweather.settle import settle_pending
from kweather.storage import DB
from kweather.sure5 import SCHEMA, choose_legs, record_sure5, settle_sure5, stats

GAMES = ["26DEC05ATLMIA", "26DEC05BOSNYK", "26DEC05LALDEN", "26DEC05PHXSAC", "26DEC05CHIMIL", "26DEC05DALHOU"]


def tk(i, n=3):
    return f"KXNBA3PT-{GAMES[i]}-P{i}X{n}-{n}"


class Sure5(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        self.cfg = dict(cfg, combos=dict(cfg["combos"], sure5={"enabled": True, "after_et": "16:00"}))

    def tearDown(self):
        self.d.cleanup()

    def ev(self, ticker, prob, price, side="no", run_id=1, skip=None, start="2026-12-06T00:30:00+00:00"):
        self.db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker,
                     market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged,
                     skip_reason, model_version, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (run_id, "x", "props", None, ticker, ticker.rsplit("-", 1)[0], "2026-12-05",
                   f"Player {ticker[-6:]}: 3+ threes", side, prob, price, 0.01, 1.0, 50, 0, skip, "m", "r"))
        if start:
            self.db.x("INSERT OR REPLACE INTO market_starts VALUES (?,?)", (ticker, start))

    def up(self, now="2026-12-05T21:30:00+00:00"):   # 4:30 PM ET
        return SimpleNamespace(db=self.db, cfg=self.cfg, now_iso=now)

    def test_logs_five_from_different_games_once_a_day(self):
        for i in range(5):
            self.ev(tk(i), 0.93, 0.90)
        self.ev(tk(0, 4), 0.97, 0.95)   # same game as leg 0: only the likelier one counts
        self.assertEqual(record_sure5(self.up(), 1), 1)
        self.assertEqual(record_sure5(self.up(), 1), 0)   # once per day
        r = self.db.q("SELECT * FROM sure5_practice")[0]
        legs = json.loads(r["legs_json"])
        self.assertEqual(len(legs), 5)
        self.assertEqual(len({l["ticker"].split("-")[1] for l in legs}), 5)
        self.assertIn(tk(0, 4), [l["ticker"] for l in legs])
        self.assertAlmostEqual(r["price"], round(0.95 * 0.9 ** 4, 4))

    def test_waits_for_the_set_time_and_five_games(self):
        for i in range(5):
            self.ev(tk(i), 0.93, 0.90)
        self.assertEqual(record_sure5(self.up("2026-12-05T20:00:00+00:00"), 1), 0)   # 3 PM ET
        self.db.x("DELETE FROM evaluations WHERE ticker=?", (tk(4),))
        self.assertEqual(record_sure5(self.up(), 1), 0)   # only four games

    def test_skips_started_games_weak_legs_and_other_days(self):
        rows = [{"ticker": tk(i), "prob": 0.95, "price": 0.9} for i in range(6)]
        now = datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc)
        starts = {tk(i): "2026-12-06T00:30:00+00:00" for i in range(6)}
        starts[tk(0)] = "2026-12-05T21:00:00+00:00"     # already started
        starts[tk(1)] = "2026-12-06T18:00:00+00:00"     # tomorrow
        self.assertEqual(choose_legs(rows, starts, now), [])   # four left
        for i in range(5):
            self.ev(tk(i), 0.88 if i == 0 else 0.93, 0.90)   # app under 90% on one leg
        self.assertEqual(record_sure5(self.up(), 1), 0)

    def test_graded_lost_early_won_when_all_win_and_singles(self):
        for i in range(5):
            self.ev(tk(i), 0.93, 0.90)
        record_sure5(self.up(), 1)
        self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (tk(0), "e", "yes", "", ""))   # No leg lost
        self.assertEqual(settle_sure5(self.db, "now"), 1)
        r = self.db.q("SELECT * FROM sure5_practice")[0]
        self.assertEqual(r["result"], "lost")
        self.assertIsNone(r["singles_pnl"])   # waits for every leg
        for i in range(1, 5):
            self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (tk(i), "e", "no", "", ""))
        settle_sure5(self.db, "now")
        r = self.db.q("SELECT * FROM sure5_practice")[0]
        self.assertEqual(r["singles_won"], 4)
        s = stats(self.db, "2026-12-05")
        self.assertEqual((s["n"], s["won"], s["singles_n"]), (1, 0, 1))
        self.assertLess(s["pnl"], 0)
        h = render_sure5_practice({"sure5": s}, self.cfg)
        self.assertIn("All five won on 0 of 1 day", h)
        self.assertIn("Same legs as 5 single bets", h)
        self.assertIn("Today's combo", h)

    def test_won_through_settle_pending(self):
        for i in range(5):
            self.ev(tk(i), 0.93, 0.90)
        record_sure5(self.up(), 1)
        for i in range(5):
            self.db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (tk(i), "e", "no", "", ""))

        class K:
            def event_markets(self, ev):
                return []
        settle_pending(self.db, K(), datetime(2026, 12, 6, 15, tzinfo=timezone.utc), self.cfg)
        r = self.db.q("SELECT * FROM sure5_practice")[0]
        self.assertEqual(r["result"], "won")
        self.assertAlmostEqual(r["pnl_dollars"], round(1 - r["price"] - r["fee"], 4))

    def test_card_never_breaks_on_odd_rows(self):
        self.db.x(SCHEMA)
        self.db.x("INSERT INTO sure5_practice (day, legs_json, price, result) VALUES (?,?,?,?)",
                  ("2026-12-05", "not json", None, None))
        self.db.x("INSERT INTO sure5_practice (day, legs_json, price, result) VALUES (?,?,?,?)",
                  (None, json.dumps([{"ticker": "X"}]), 0.6, "won"))
        s = stats(self.db, "2026-12-05")
        self.assertIn("Five sure things", render_sure5_practice({"sure5": s}, self.cfg))
        self.assertIn("Nothing logged yet", render_sure5_practice({}, self.cfg))
        self.assertEqual(render_sure5_practice({}, load_config() | {"combos": {}}), "")


if __name__ == "__main__":
    unittest.main()
