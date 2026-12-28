"""Dec 28 (her "Yes to 1"): the "Started" label fix. A Sunday game read Started on Saturday
because one of its markets had Friday night's start saved, and the page took the earliest."""
import re
import unittest
from datetime import date, datetime, timezone

from kweather import closing
from kweather.storage import DB
from kweather.playerstats import LeagueInfo
from kweather.digest import _game_start_ms, _game_rows

SUN = "2026-12-28T02:00:00Z"      # Sun Dec 27, 9:00 PM ET (Philadelphia at the Clippers)
FRI = "2026-12-27T03:30:00Z"      # Fri Dec 26, 10:30 PM ET (the Clippers' Friday game)
BAD = "KXNBAREB-26DEC27PHILAC-LACBMILLER18-2"


def _db():
    db = DB(":memory:")
    closing.use_db(db)
    return db


def _starts(db, rows):
    for t, st in rows:
        closing.save_start(db, t, st)


class StartForUsesTheMarketDate(unittest.TestCase):
    def setUp(self):
        self.db = _db()
        for gid, st in (("fri", FRI), ("sun", SUN)):
            self.db.x("INSERT INTO upcoming_games VALUES (?,?,?,?,?,?)",
                      ("nba", gid, st, "LA Clippers", "Opponent", "2026-12-26T00:00:00Z"))
        now = datetime(2026, 12, 27, 4, 0, tzinfo=timezone.utc)   # Fri 11 PM ET, during Friday's game
        self.info = LeagueInfo(self.db, "nba", {}, now)

    def test_sunday_market_gets_sundays_start(self):
        st = self.info.start_for("LA Clippers", date(2026, 12, 27))
        self.assertEqual(st, datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc))

    def test_no_game_that_day_is_unknown_not_another_night(self):
        self.assertIsNone(self.info.start_for("LA Clippers", date(2026, 12, 29)))

    def test_without_a_date_it_still_finds_the_next_game(self):
        self.assertEqual(self.info.start_for("LA Clippers"), datetime(2026, 12, 27, 3, 30, tzinfo=timezone.utc))


class FallbackTwinThenMajority(unittest.TestCase):
    def setUp(self):
        self.db = _db()
        _starts(self.db, [(BAD, FRI), ("KXNBAPTS-26DEC27PHILAC-PHITMAXEY0-15", SUN),
                          ("KXNBAREB-26DEC27PHILAC-PHIJEMBIID21-10", SUN), ("KXNBAGAME-26DEC27PHILAC-PHI", SUN)])

    def test_twin_listing_uses_its_twins_start(self):
        t = closing.game_start("KXNBAPTSPROT-26DEC27PHILAC-PHITMAXEY0-15")
        self.assertEqual(t, datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc))

    def test_no_own_or_twin_start_takes_the_games_usual_start_not_the_earliest(self):
        t = closing.game_start("KXNBAAST-26DEC27PHILAC-PHIKOUBRE3-4")
        self.assertEqual(t, datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc))

    def test_own_start_is_still_its_own(self):
        closing.use_db(self.db)
        self.assertEqual(closing.game_start("KXNBAGAME-26DEC27PHILAC-PHI"),
                         datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc))

    def test_majority_ties_go_to_the_earliest(self):
        self.assertEqual(closing.majority_start(["2026-12-28T03:00:00Z", "2026-12-28T02:00:00Z"]),
                         "2026-12-28T02:00:00Z")


class RepairSavedStarts(unittest.TestCase):
    def test_a_start_saved_a_day_early_is_saved_again(self):
        db = _db()
        _starts(db, [(BAD, FRI), ("KXNBAGAME-26DEC27PHILAC-PHI", SUN), ("KXNBAGAME-26DEC27PHILAC-LAC", SUN)])
        self.assertEqual(closing.repair_nba_starts(db), 1)
        self.assertEqual(closing.start_of(db, BAD), SUN)
        self.assertEqual(closing.repair_nba_starts(db), 0)   # nothing left to fix

    def test_the_26_starts_already_affected(self):
        db = _db()
        rows = []
        for i in range(20):   # the Clippers game: 20 markets with Friday's start
            rows.append((f"KXNBAREB-26DEC27PHILAC-LACP{i}-{i + 2}", FRI))
        for i in range(6):    # a second game read the same way
            rows.append((f"KXNBAPTS-26DEC27MILNYK-NYKP{i}-{i + 10}", "2026-12-27T00:30:00Z"))
        rows += [("KXNBAGAME-26DEC27PHILAC-PHI", SUN), ("KXNBAGAME-26DEC27MILNYK-MIL", "2026-12-28T00:00:00Z")]
        _starts(db, rows)
        self.assertEqual(closing.repair_nba_starts(db), 26)
        self.assertEqual(closing.start_of(db, "KXNBAREB-26DEC27PHILAC-LACP0-2"), SUN)
        self.assertEqual(closing.start_of(db, "KXNBAPTS-26DEC27MILNYK-NYKP0-10"), "2026-12-28T00:00:00Z")

    def test_other_sports_and_games_with_no_good_start_are_left_alone(self):
        db = _db()
        hawaii = ("KXNCAAMBGAME-26DEC27UCLAHAW-HAW", "2026-12-28T05:00:00Z")   # 12 AM ET, next day: real
        lone = ("KXNBAPTS-26DEC27DENPHX-DENP1-20", FRI)                       # nothing to compare with
        _starts(db, [hawaii, lone])
        self.assertEqual(closing.repair_nba_starts(db), 0)
        self.assertEqual(closing.start_of(db, hawaii[0]), hawaii[1])
        self.assertEqual(closing.start_of(db, lone[0]), FRI)


class HeadingAndBetLinesAgree(unittest.TestCase):
    def test_my_bets_heading_matches_each_line(self):
        starts = {BAD: FRI, "KXNBAPTS-26DEC27PHILAC-PHITMAXEY0-15": SUN,
                  "KXNBAREB-26DEC27PHILAC-PHIJEMBIID21-10": SUN, "KXNBAGAME-26DEC27PHILAC-PHI": SUN}
        g = {"starts": starts}
        # her bets: two twin listings with no start of their own, on the same game
        rows = [{"ticker": "KXNBAPTSPROT-26DEC27PHILAC-PHITMAXEY0-15", "contracts": 2},
                {"ticker": "KXNBAPTSPROT-26DEC27PHILAC-PHILEBRON10-10", "contracts": 1}]
        now_ms = int(datetime(2026, 12, 27, 18, 0, tzinfo=timezone.utc).timestamp() * 1000)  # Sun 1 PM ET
        html = _game_rows(g, rows, lambda r: f"<i>{_game_start_ms(g, r['ticker'])}</i>", now_ms)
        self.assertNotIn("Started", html)
        self.assertIn("Sun 9:00 PM ET", html)
        want = int(datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(re.findall(r"<i>(\d+)</i>", html), [str(want)] * 2)


if __name__ == "__main__":
    unittest.main()
