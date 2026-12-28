"""Dec 5: NFL props seen before game day stay off Bet now (practice only, still on Record) and
come back on game day. NFL prop picks first shown more than a day ahead lost $2.33 a share over
79; on game day they were up $5.11 over 74, and prices barely moved before kickoff."""
import os
import tempfile
import unittest
from datetime import date, datetime

from kweather.closing import practice_only
from kweather.config import load_config as _load_config


def load_config():
    """Dec 22: NBA threes No moved to practice only. These tests use it as a Bet now No series,
    so they keep it off the practice list."""
    import copy
    c = copy.deepcopy(_load_config())
    po = c["picks"]["practice_only"]
    po["no_series"] = [s for s in po.get("no_series") or [] if s != "KXNBA3PT"]
    return c
from kweather.digest import render_picks
from kweather.storage import DB
from kweather.topup import top_up

from tests.test_other_line import group_of, prop

NFL = "KXNFLRECYDS-26DEC06PHIARI-ARISFEHOKO-4"
SAT_10AM = "2026-12-05T15:00:00+00:00"
SAT_11PM = "2026-12-06T04:00:00+00:00"   # still Saturday in Eastern time
SUN_9AM = "2026-12-06T14:00:00+00:00"


def nfl(**kw):
    base = dict(ticker=NFL, event_ticker="KXNFLRECYDS-26DEC06PHIARI", market_date="2026-12-06",
                label="Simi Fehoko (Arizona) 4+ receptions, Philadelphia at Arizona, Sun 4:05 PM ET")
    base.update(kw)
    return prop(**base)


class Rule(unittest.TestCase):
    cfg = load_config()

    def test_before_game_day_is_practice(self):
        self.assertTrue(practice_only(nfl(evaluated_at=SAT_10AM, logged_at=SAT_10AM), self.cfg))
        self.assertTrue(practice_only(nfl(evaluated_at=SAT_11PM, logged_at=SAT_10AM), self.cfg))

    def test_comes_back_on_game_day(self):
        # first shown Saturday, still a pick in Sunday morning's update
        self.assertFalse(practice_only(nfl(evaluated_at=SUN_9AM, logged_at=SAT_10AM), self.cfg))

    def test_row_from_picks_goes_by_first_shown(self):
        self.assertTrue(practice_only({"category": "props", "ticker": NFL, "side": "no", "price": 0.73,
                                       "market_date": "2026-12-06", "created_at": SAT_10AM}, self.cfg))

    def test_yes_side_too_and_nba_untouched(self):
        self.assertTrue(practice_only(nfl(side="yes", evaluated_at=SAT_10AM), self.cfg))
        self.assertFalse(practice_only(prop(market_date="2026-12-06", evaluated_at=SAT_10AM,
                                            logged_at="2026-12-05T19:00:00+00:00"), self.cfg))

    def test_nfl_game_winners_untouched(self):
        self.assertFalse(practice_only(nfl(category="sports", side="yes", ticker="KXNFLGAME-26DEC06PHIARI-PHI",
                                           evaluated_at=SAT_10AM), self.cfg))


class Page(unittest.TestCase):
    cfg = load_config()

    def test_off_bet_now_with_a_note(self):
        early = nfl(evaluated_at=SAT_10AM, logged_at=SAT_10AM, tier="smaller")
        h = render_picks({"picks": [early], "likely": [], "vs_market": {}, "mine": {}}, self.cfg, date(2026, 12, 5))
        self.assertNotIn(f"data-tk='{NFL}'", h)
        self.assertIn("Counted somewhere else", h)  # Dec 27 (her yes to design fix 6): one practice list, by Record's names

    def test_shown_on_game_day(self):
        p = nfl(evaluated_at=SUN_9AM, logged_at=SAT_10AM, tier="likely")   # Dec 28: small picks are on Game day's Watchlist
        h = render_picks({"picks": [p], "likely": [], "vs_market": {}, "mine": {}}, self.cfg, date(2026, 12, 6))
        self.assertEqual(group_of(h, NFL), "notbet")


class TopUp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        self.cfg = dict(cfg, picks=dict(cfg["picks"], smaller=dict(cfg["picks"]["smaller"], aim=1)))

    def tearDown(self):
        self.d.cleanup()

    def up(self, when):
        class Up:
            pass
        u = Up()
        u.db, u.cfg, u.now, u.now_iso = self.db, self.cfg, datetime.fromisoformat(when), when
        return u

    def ev(self, ticker, day, ev_c):
        self.db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker,
                     market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged,
                     skip_reason, model_version, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (1, SAT_10AM, "props", "x", ticker, ticker.rsplit("-", 2)[0], day, "x", "no",
                   0.88, 0.80, 0.01, ev_c, 100, 0, "expected gain 3¢ is under 5¢", "v", None))

    def test_saturday_nfl_logged_as_practice(self):
        self.ev(NFL, "2026-12-06", 4)
        self.assertEqual(top_up(self.up(SAT_10AM), 1)["added"], 1)
        row = self.db.q("SELECT * FROM picks WHERE ticker=?", (NFL,))[0]
        self.assertTrue(practice_only(row, self.cfg))
        # the same pick seen in Sunday's update is a Bet now pick
        self.assertFalse(practice_only(nfl(evaluated_at=SUN_9AM, logged_at=row["created_at"]), self.cfg))

if __name__ == "__main__":
    unittest.main()
