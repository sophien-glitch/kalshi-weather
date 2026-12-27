"""Dec 4: NBA prop odds are read at set times before games (noon, 4 and 6:30 PM Eastern) and
NBA props priced from odds more than 3 hours old stay off Bet now (practice only, still on
Record). Picks first flagged on odds 3 to 8 hours old lost the most."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather.closing import odds_age_hours, practice_only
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
from kweather.props import last_read_time, odds_since, record_per_player
from kweather.storage import DB

from tests.test_other_line import group_of, prop

TIMES = ["12:00", "16:00", "18:30"]
AT_7PM = "2026-12-04T00:00:00+00:00"        # Dec 3, 7 PM Eastern
ODDS_6_35 = "2026-12-03T23:35:00+00:00"     # 6:35 PM Eastern
ODDS_NOON = "2026-12-03T17:05:00+00:00"     # 12:05 PM Eastern
NFL = "KXNFLRECYDS-26DEC01KCLAR-KCTKELCE87-7"
PTS = "KXNBAPTS-26DEC03BKNCHA-CHAMBRIDGES1-25"


def et(y, mo, d, h, mi):
    """A US Eastern wall-clock time in December (UTC-5) as an aware UTC datetime."""
    return datetime(y, mo, d, h + 5, mi, tzinfo=timezone.utc) if h + 5 < 24 else \
        datetime(y, mo, d + 1, h + 5 - 24, mi, tzinfo=timezone.utc)


class ReadTimes(unittest.TestCase):
    def test_latest_time_passed_today(self):
        self.assertEqual(last_read_time(et(2026, 12, 4, 12, 5), TIMES).hour, 12)
        self.assertEqual(last_read_time(et(2026, 12, 4, 17, 35), TIMES).hour, 16)
        got = last_read_time(et(2026, 12, 4, 18, 35), TIMES)
        self.assertEqual((got.hour, got.minute), (18, 30))

    def test_before_the_first_goes_back_to_last_night(self):
        got = last_read_time(et(2026, 12, 4, 9, 5), TIMES)
        self.assertEqual((got.day, got.hour, got.minute), (3, 18, 30))

    def test_none_without_times(self):
        self.assertIsNone(last_read_time(et(2026, 12, 4, 9, 5), None))
        self.assertIsNone(last_read_time(et(2026, 12, 4, 9, 5), []))

    def test_since_compares_with_saved_utc_times(self):
        # Dec 4: at 6:57 PM ET the 3:56 PM read (20:56 UTC) must count as too old. An Eastern
        # string ("18:30-05:00") sorted after it as text, so the 6:30 PM read never happened.
        since = odds_since(et(2026, 12, 4, 18, 57), {"odds_at_et": TIMES}, 18)
        self.assertEqual(since, "2026-12-04T23:30:00+00:00")
        self.assertLess("2026-12-04T20:56:11+00:00", since)
        self.assertGreater("2026-12-04T23:35:00+00:00", since)
        # no set times: just the last `every` hours
        self.assertEqual(odds_since(et(2026, 12, 4, 18, 57), {}, 8), "2026-12-04T15:57:00+00:00")

    def test_nba_reads_before_games_and_nfl_unchanged(self):
        lgs = {lg["name"]: lg for lg in load_config()["props"]["leagues"]}
        # Dec 14: 9 PM read for late games; Dec 19: noon, 3, 6, 9 so noon odds don't age out an hour before the next read
        self.assertEqual(lgs["NBA"]["odds_at_et"], ["12:00", "15:00", "18:00", "21:00"])
        self.assertNotIn("odds_at_et", lgs.get("NFL", {}))


class Rule(unittest.TestCase):
    cfg = load_config()

    def test_age(self):
        self.assertAlmostEqual(odds_age_hours(prop(evaluated_at=AT_7PM, odds_at=ODDS_NOON)), 6 + 55 / 60)
        self.assertIsNone(odds_age_hours(prop(evaluated_at=AT_7PM)))
        # a row from picks goes by when the pick was first shown
        self.assertAlmostEqual(odds_age_hours({"created_at": AT_7PM, "odds_at": ODDS_6_35}), 25 / 60)

    def test_old_odds_are_practice(self):
        self.assertTrue(practice_only(prop(evaluated_at=AT_7PM, odds_at=ODDS_NOON, logged_at=AT_7PM), self.cfg))
        self.assertFalse(practice_only(prop(evaluated_at=AT_7PM, odds_at=ODDS_6_35, logged_at=AT_7PM), self.cfg))

    def test_no_odds_time_means_no_change(self):
        # recent-games picks use no sportsbook odds; older rows never saved the time
        self.assertFalse(practice_only(prop(evaluated_at=AT_7PM, odds_at=None, logged_at=AT_7PM), self.cfg))

    def test_nba_only(self):
        self.assertFalse(practice_only(prop(ticker=NFL, evaluated_at=AT_7PM, odds_at=ODDS_NOON,
                                            logged_at=AT_7PM), self.cfg))

    def test_comes_back_after_a_fresh_read(self):
        # first shown in the afternoon on noon odds, then 6:35 PM odds are read
        p = prop(logged_at="2026-12-03T21:00:00+00:00", evaluated_at=AT_7PM, odds_at=ODDS_6_35)
        self.assertFalse(practice_only(p, self.cfg))


class Page(unittest.TestCase):
    cfg = load_config()

    def test_off_bet_now_with_a_note(self):
        old = prop(ticker=PTS, evaluated_at=AT_7PM, odds_at=ODDS_NOON, logged_at=AT_7PM)
        new = prop(evaluated_at=AT_7PM, odds_at=ODDS_6_35, logged_at=AT_7PM)
        g = {"picks": [old, new], "likely": [], "vs_market": {}, "mine": {}}
        h = render_picks(g, self.cfg, date(2026, 12, 3))
        self.assertNotIn(f"data-tk='{PTS}'", h)
        self.assertEqual(group_of(h, new["ticker"]), "notbet")
        self.assertIn("Counted somewhere else", h)  # Dec 27 (her yes to design fix 6): one practice list, by Record's names


class OnePerPlayer(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))

    def tearDown(self):
        self.d.cleanup()

    def test_a_pick_on_old_odds_doesnt_claim_the_player(self):
        cfg = load_config()

        class Up:
            pass
        up = Up()
        up.db, up.cfg, up.now_iso = self.db, cfg, AT_7PM
        recorded = []
        up.record = lambda run_id, cat, lg, m, d, e, v: recorded.append((m["ticker"], e["flagged"])) or e["flagged"]
        self.db.x("""INSERT INTO picks (created_at, category, ticker, event_ticker, side, price, odds_at)
                     VALUES (?,?,?,?,?,?,?)""",
                  ("2026-12-03T22:00:00+00:00", "props", PTS, "KXNBAPTS-26DEC03BKNCHA", "no", 0.80, ODDS_NOON))  # 5 PM on noon odds
        other = "KXNBAPTS-26DEC03BKNCHA-CHAMBRIDGES1-30"
        e = {"side": "no", "flagged": 1, "ev_cents": 6.0, "reason": "x", "skip_reason": None}
        n = record_per_player(up, 2, "NBA", [({"ticker": other}, "2026-12-03", e, "v", "Miles Bridges", False)], {})
        self.assertEqual(n, 1)
        self.assertEqual(recorded, [(other, 1)])

    def test_a_shown_pick_still_claims_the_player(self):
        cfg = load_config()

        class Up:
            pass
        up = Up()
        up.db, up.cfg, up.now_iso = self.db, cfg, AT_7PM
        up.record = lambda run_id, cat, lg, m, d, e, v: e["flagged"]
        self.db.x("""INSERT INTO picks (created_at, category, ticker, event_ticker, side, price, odds_at)
                     VALUES (?,?,?,?,?,?,?)""",
                  ("2026-12-03T23:40:00+00:00", "props", PTS, "KXNBAPTS-26DEC03BKNCHA", "no", 0.80, ODDS_6_35))
        e = {"side": "no", "flagged": 1, "ev_cents": 6.0, "reason": "x", "skip_reason": None}
        n = record_per_player(up, 2, "NBA", [({"ticker": "KXNBAPTS-26DEC03BKNCHA-CHAMBRIDGES1-30"}, "2026-12-03",
                                              e, "v", "Miles Bridges", False)], {})
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main()
