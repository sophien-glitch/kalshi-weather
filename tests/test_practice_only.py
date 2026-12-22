"""Dec 3: two more kinds of No player prop stay off Bet now but keep their practice record:
NBA rebounds No (won 54 of 78 when prices implied about 57) and NBA No props first shown
before noon Eastern (won 56 of 89 when prices implied about 65). NFL mornings were about even,
so they still show."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather import closing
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

from tests.test_other_line import group_of, held, prop

MORNING = "2026-12-01T15:00:00+00:00"     # 10 AM Eastern
AFTERNOON = "2026-12-01T19:00:00+00:00"   # 2 PM Eastern
REB = "KXNBAREB-26DEC01BKNCHA-CHACWHITE3-6"
NFL = "KXNFLRECYDS-26DEC01KCLAR-KCTKELCE87-7"


class Rule(unittest.TestCase):
    cfg = load_config()

    def setUp(self):
        closing.use_db(None)   # no start times: the time-of-day fallback

    def test_rebounds_no_only(self):
        self.assertTrue(practice_only(prop(ticker=REB, logged_at=AFTERNOON), self.cfg))
        self.assertFalse(practice_only(prop(ticker=REB, side="yes", logged_at=AFTERNOON), self.cfg))

    def test_nba_morning_by_first_shown(self):
        self.assertTrue(practice_only(prop(logged_at=MORNING), self.cfg))
        self.assertFalse(practice_only(prop(logged_at=AFTERNOON), self.cfg))
        # the time a pick was first shown wins over this run's time
        self.assertTrue(practice_only(prop(logged_at=MORNING, evaluated_at=AFTERNOON), self.cfg))
        self.assertTrue(practice_only(prop(), self.cfg, MORNING))

    def test_nfl_mornings_and_games_still_show(self):
        self.assertFalse(practice_only(prop(ticker=NFL, logged_at=MORNING), self.cfg))
        self.assertFalse(practice_only(prop(category="sports", side="yes", ticker="KXNFLGAME-26DEC01BUFNE-BUF",
                                            logged_at=MORNING), self.cfg))

    def test_nba_and_college_winners_are_practice(self):
        # Dec 15, her yes: men's college basketball and NBA game winners behind after fees.
        for t in ("KXNBAGAME-26DEC01BKNCHA-CHA", "KXNCAAMBGAME-26DEC01DUKEUNC-DUKE"):
            self.assertTrue(practice_only(prop(category="sports", side="yes", ticker=t, logged_at=AFTERNOON),
                                          self.cfg), t)

    def test_off_when_not_set(self):
        cfg = dict(self.cfg, picks={k: v for k, v in self.cfg["picks"].items() if k != "practice_only"})
        self.assertFalse(practice_only(prop(ticker=REB, logged_at=MORNING), cfg))


class Page(unittest.TestCase):
    cfg = load_config()

    def setUp(self):
        closing.use_db(None)

    def page(self, picks, mine=None):
        g = {"picks": picks, "likely": [], "vs_market": {}, "mine": mine or {}}
        return g, render_picks(g, self.cfg, date(2026, 12, 1))

    def test_kept_off_bet_now_and_counted_as_practice(self):
        early = prop(logged_at=MORNING)
        reb = prop(ticker=REB, logged_at=AFTERNOON, tier="smaller")
        late = prop(ticker="KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-25", logged_at=AFTERNOON)
        g, h = self.page([early, reb, late])
        self.assertNotIn(f"data-tk='{early['ticker']}'", h)
        self.assertNotIn(f"data-tk='{REB}'", h)
        self.assertEqual(group_of(h, late["ticker"]), "notbet")
        self.assertEqual(len(g["hidden_today"]), 2)
        self.assertIn("NBA rebounds No", h)
        self.assertIn("NBA No props first shown 12 or more hours before tip-off", h)

    def test_one_you_hold_still_shows_under_you_have(self):
        early = prop(logged_at=MORNING)
        _, h = self.page([early], {(early["ticker"], "no"): held()})
        self.assertEqual(group_of(h, early["ticker"]), "bet")


class TopUp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        cfg = load_config()
        self.cfg = dict(cfg, picks=dict(cfg["picks"], smaller=dict(cfg["picks"]["smaller"], aim=2)))

    def tearDown(self):
        self.d.cleanup()

    def up(self, when):
        t = datetime.fromisoformat(when)

        class Up:
            pass
        u = Up()
        u.db, u.cfg, u.now, u.now_iso = self.db, self.cfg, t, when
        return u

    def ev(self, run, ticker, ev_c=3.0, price=0.80):
        self.db.x("INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker, market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged, skip_reason, model_version, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (run, None, "props", None, ticker, ticker.rsplit("-", 2)[0] + "-" + ticker.split("-")[1],
                   "2026-12-01", "x", "no", 0.88, price, 0.01, ev_c, 100, 0, "expected gain 3¢ is under 5¢",
                   "v", None))

    def tiers(self):
        return {r["ticker"]: r["tier"] for r in self.db.q("SELECT ticker, tier FROM picks")}

    def test_morning_nba_leaves_room_and_nfl_fills_it(self):
        self.ev(1, "KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-25", ev_c=4)
        self.ev(1, "KXNBAPTS-26DEC01BKNCHA-CHACWHITE3-20", ev_c=3.5)
        self.ev(1, "KXNBAAST-26DEC01BKNCHA-CHALBALL2-8", ev_c=3.2)
        self.ev(1, NFL, ev_c=3)
        self.ev(1, "KXNFLRECYDS-26DEC01KCLAR-LARPNACUA17-6", ev_c=2.5)
        out = top_up(self.up(MORNING), 1)
        # two NBA ones logged as practice (their own allowance of 2), and both NFL ones
        # still fill the 2 places on Bet now
        self.assertEqual(out["added"], 4)
        self.assertIn(NFL, self.tiers())
        self.assertIn("KXNFLRECYDS-26DEC01KCLAR-LARPNACUA17-6", self.tiers())

    def test_practice_has_its_own_cap(self):
        for i, name in enumerate(["CHAMBRIDGES1", "CHACWHITE3", "CHALBALL2", "CHABMILLER24"]):
            self.ev(1, f"KXNBAPTS-26DEC01BKNCHA-{name}-25", ev_c=4 - i * 0.1)
        self.assertEqual(top_up(self.up(MORNING), 1)["added"], 2)   # aim is 2 here

    def test_practice_pick_doesnt_claim_the_player(self):
        self.ev(1, "KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-25")
        top_up(self.up(MORNING), 1)
        # afternoon: another line on the same player can still go on Bet now
        self.ev(2, "KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-30", ev_c=3)
        self.assertEqual(top_up(self.up(AFTERNOON), 2)["added"], 1)
        self.assertIn("KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-30", self.tiers())

    def test_shown_pick_still_one_per_player(self):
        self.ev(1, "KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-25", ev_c=4)
        self.ev(1, "KXNBAPTS-26DEC01BKNCHA-CHAMBRIDGES1-30", ev_c=3)
        self.assertEqual(top_up(self.up(AFTERNOON), 1)["added"], 1)


if __name__ == "__main__":
    unittest.main()


class HoursBeforeTip(unittest.TestCase):
    """Dec 14: with the game's start time known, NBA No props go by hours before tip-off."""
    cfg = load_config()

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        # tip-off 7:30 PM Eastern on Dec 1 (00:30 UTC Dec 2), set on the game's winner market
        self.db.x("INSERT INTO market_starts (ticker, start) VALUES (?, ?)",
                  ("KXNBAGAME-26DEC01BKNCHA-CHA", "2026-12-02T00:30:00+00:00"))
        self.db.commit()

    def tearDown(self):
        closing.use_db(None)
        self.d.cleanup()

    def test_late_morning_comes_back_early_morning_stays_practice(self):
        eleven = "2026-12-01T16:00:00+00:00"   # 11 AM ET, 8.5 hours before tip
        six = "2026-12-01T11:00:00+00:00"      # 6 AM ET, 13.5 hours before tip
        self.assertFalse(practice_only(prop(logged_at=eleven), self.cfg))
        self.assertTrue(practice_only(prop(logged_at=six), self.cfg))
        self.assertFalse(practice_only(prop(logged_at=AFTERNOON), self.cfg))

    def test_yes_props_and_nfl_untouched(self):
        six = "2026-12-01T11:00:00+00:00"
        self.assertFalse(practice_only(prop(side="yes", logged_at=six), self.cfg))
        self.assertFalse(practice_only(prop(ticker=NFL, logged_at=six), self.cfg))
