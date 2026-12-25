"""Dec 25 (her yes to 1 to 4): a 9 AM odds read on days whose first NBA game starts before 2 PM,
a date more than 6 months out says so, and each Record row names the span its picks cover."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather import digest, props
from kweather.config import load_config
from kweather.storage import DB

CFG = load_config()
NBA = [lg for lg in CFG["props"]["leagues"] if lg["name"] == "NBA"][0]


class EarlyRead(unittest.TestCase):
    def _db(self, d, start):
        db = DB(os.path.join(d, "t.db"))
        db.x("INSERT INTO props_lines (fetched_at, league, player, stat, line, p_over, books, start) VALUES (?,?,?,?,?,?,?,?)",
             ("2026-12-25T02:16:24+00:00", "NBA", "x", "points", 9.5, 0.6, 5, start))
        return db

    def test_noon_game_adds_9_am(self):
        with tempfile.TemporaryDirectory() as d:
            db = self._db(d, "2026-12-25T17:00:00+00:00")   # noon ET
            now = datetime(2026, 12, 25, 14, 30, tzinfo=timezone.utc)   # 9:30 AM ET
            self.assertEqual(props.read_times(db, NBA, now), ["09:00", "12:00", "15:00", "18:00", "21:00"])
            self.assertEqual(props.last_read_time(now, props.read_times(db, NBA, now)).hour, 9)
            lg = dict(NBA, odds_today_et=props.read_times(db, NBA, now))
            self.assertTrue(props.odds_since(now, lg, 18).startswith("2026-12-25T14:00"))

    def test_evening_games_keep_four_reads(self):
        with tempfile.TemporaryDirectory() as d:
            db = self._db(d, "2026-12-26T00:30:00+00:00")   # 7:30 PM ET
            now = datetime(2026, 12, 25, 13, 0, tzinfo=timezone.utc)
            self.assertEqual(props.read_times(db, NBA, now), NBA["odds_at_et"])


class Dates(unittest.TestCase):
    def test_far_dates_say_more_than_6_months(self):
        st = {"n": 3, "add7": 1}
        self.assertEqual(digest._reach_words(st, date(2026, 12, 25)),
                         "At last week's pace it needs more than 6 months to reach 100.")
        st = {"n": 11, "add7": 4}   # 23 weeks: keeps its date
        self.assertEqual(digest._reach_words(st, date(2026, 12, 25)), "At last week's pace it reaches 100 around Jun 4.")

    def test_span_names_what_picks_cover(self):
        t = date(2026, 12, 25)
        self.assertEqual(digest._span_words({"first": "2026-12-21"}, t), "since Dec 21")
        self.assertEqual(digest._span_words({"first": "2026-11-20"}, t), "last 3 weeks")
        self.assertEqual(digest._span_words({"first": "2026-12-05", "span": "6w"}, t), "since Dec 5")
        self.assertEqual(digest._span_words({"first": "2026-11-01", "span": "6w"}, t), "last 6 weeks")
        self.assertEqual(digest._span_words({"first": "2026-11-22", "weekly": True}, t), "last 6 game weeks")
        self.assertEqual(digest._over_span({"first": "2026-12-21"}), "since Dec 21")

    def test_test_cards_name_their_span(self):
        for fn, want in ((digest.render_home_away, "Every pick since Nov 20"),
                         (digest.render_started_keep, "Every pick since Dec 18")):
            self.assertIn(want, fn({}, CFG))


if __name__ == "__main__":
    unittest.main()
