"""Smaller bets: thin days get filled with the best bets still ahead after the fee."""
import os
import tempfile
import unittest
from datetime import datetime, timezone

from kweather.config import load_config as _load_config


def load_config():
    """Dec 22: NBA threes No moved to practice only. These tests use it as a Bet now No series,
    so they keep it off the practice list."""
    import copy
    c = copy.deepcopy(_load_config())
    po = c["picks"]["practice_only"]
    po["no_series"] = [s for s in po.get("no_series") or [] if s != "KXNBA3PT"]
    po.pop("away_series", None)   # Dec 23: these tests use away players' points No as Bet now picks
    return c
from kweather.digest import is_hidden, risk_line
from kweather.storage import DB
from kweather.topup import top_up

NOW = datetime(2026, 11, 24, 20, 0, tzinfo=timezone.utc)   # 3 PM Eastern
DAY = "2026-11-24"


class Up:
    def __init__(self, db, cfg):
        self.db, self.cfg, self.now = db, cfg, NOW
        self.now_iso = NOW.isoformat(timespec="seconds")


def ev(db, ticker, side="no", prob=0.9, price=0.86, ev_c=3.0, cat="props", flagged=0, size=100,
       skip="expected gain 3.0¢ is under 5¢", date=DAY):
    db.x("INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker, market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged, skip_reason, model_version, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (1, NOW.isoformat(), cat, "NBA", ticker, ticker.rsplit("-", 2)[0] + "-" + ticker.split("-")[1],
          date, "x", side, prob, price, 0.01, ev_c, size, flagged, None if flagged else skip, "v", None))


class Smaller(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        # These checks are about how the daily cap works, so they pin it at 3.
        pk = cfg["picks"]
        self.cfg = dict(cfg, picks=dict(pk, smaller=dict(pk["smaller"], aim=3)))
        self.up = Up(self.db, self.cfg)

    def tearDown(self):
        self.d.cleanup()

    def picks(self):
        return self.db.q("SELECT * FROM picks ORDER BY ev_cents DESC")

    def test_thin_day_gets_three_best_one_per_player(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=4.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-30", ev_c=3.5)   # same player: left out
        ev(self.db, "KXNBA3PT-26NOV24SASSAC-SACSABONIS2-12", ev_c=3.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACFOX5-30", ev_c=2.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACLAVINE8-25", ev_c=1.5)   # fourth: room for three
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACMONK1-15", side="yes", prob=0.5, price=0.4, ev_c=8)  # Yes props hidden
        out = top_up(self.up, 1, {"props-yes", "weather"})
        self.assertEqual(out["added"], 3)
        got = self.picks()
        self.assertEqual([p["tier"] for p in got], ["smaller"] * 3)
        self.assertEqual([p["ev_cents"] for p in got], [4.0, 3.0, 2.0])
        self.assertTrue(got[0]["reason"].startswith("Thin-day pick."))
        flagged = self.db.q("SELECT ticker FROM evaluations WHERE flagged=1")
        self.assertEqual(len(flagged), 3)

    def test_full_picks_count_toward_the_day(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=7.0, flagged=1)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACFOX5-30", ev_c=6.0, flagged=1)
        ev(self.db, "KXNBA3PT-26NOV24SASSAC-SACSABONIS2-12", ev_c=3.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACLAVINE8-25", ev_c=2.0)
        self.assertEqual(top_up(self.up, 1, set())["added"], 1)

    def test_skips_losers_tiny_markets_and_overpriced(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=0.5)            # under 1c
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACFOX5-30", price=0.97, prob=0.995)  # over 95c
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACLAVINE8-25", size=5)              # too few to buy
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACMONK1-25", skip="forecast is out of date")
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACMURRAY5-25", prob=0.4, price=0.3, ev_c=8)  # long shot
        self.assertEqual(top_up(self.up, 1, set())["added"], 0)

    def test_player_with_an_earlier_pick_stays_one_bet(self):
        self.db.x("""INSERT INTO picks (created_at, run_id, category, ticker, event_ticker, side, tier)
                     VALUES (?,?,?,?,?,?,?)""", (NOW.isoformat(), 0, "props",
                     "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-20", "KXNBAPTS-26NOV24SASSAC", "no", "edge"))
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=4.0)
        self.assertEqual(top_up(self.up, 1, set())["added"], 0)

    def test_eight_cents_or_more_are_regular_picks_however_many(self):
        for i, name in enumerate(["CASTLE5", "FOX5", "SABONIS10", "LAVINE8"]):
            ev(self.db, f"KXNBAPTS-26NOV24SASSAC-SAC{name}-25", ev_c=9.0 - i * 0.2)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACMONK1-25", ev_c=3.0)   # no room left for a smaller bet
        out = top_up(self.up, 1, set())
        self.assertEqual((out["regular"], out["added"]), (4, 0))
        self.assertEqual({p["tier"] for p in self.picks()}, {"eight"})
        self.assertIn("clears the 8¢ bar", self.picks()[0]["reason"])

    def test_regular_first_then_smaller_fills_the_day(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=8.5)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACFOX5-30", ev_c=4.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACLAVINE8-25", ev_c=2.0)
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SACMONK1-25", ev_c=1.5)
        out = top_up(self.up, 1, set())
        self.assertEqual((out["regular"], out["added"]), (1, 2))
        self.assertEqual([p["tier"] for p in self.picks()], ["eight", "smaller", "smaller"])

    def test_smaller_bet_from_earlier_moves_up_at_eight_cents(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=4.0)
        top_up(self.up, 1, set())
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=8.2)   # next run, the gap widened
        self.db.x("UPDATE evaluations SET run_id=2 WHERE rowid=(SELECT MAX(rowid) FROM evaluations)")
        top_up(self.up, 2, set())
        self.assertEqual([p["tier"] for p in self.picks()], ["eight"])

    def test_another_line_on_a_player_with_a_smaller_bet_stays_out(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=4.0)
        top_up(self.up, 1, set())
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-30", ev_c=9.0)
        self.db.x("UPDATE evaluations SET run_id=2 WHERE rowid=(SELECT MAX(rowid) FROM evaluations)")
        self.assertEqual(top_up(self.up, 2, set())["regular"], 0)

    def test_can_be_turned_off(self):
        ev(self.db, "KXNBAPTS-26NOV24SASSAC-SASCASTLE5-25", ev_c=4.0)
        self.up.cfg = dict(self.cfg, picks=dict(self.cfg["picks"], smaller={"enabled": False}))
        self.assertEqual(top_up(self.up, 1, set())["added"], 0)

    def test_page_words(self):
        p = {"price": 0.92, "fee": 0.01, "tier": "smaller", "category": "props", "side": "yes"}
        self.assertEqual(risk_line(p), "Risk 93¢ to win 7¢ a share (fee included)")
        self.assertFalse(is_hidden(p, {"picks": {"hidden_kinds": ["props-yes"]}}))


if __name__ == "__main__":
    unittest.main()
