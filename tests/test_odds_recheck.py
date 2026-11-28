"""A league whose last odds check found no game with enough books isn't asked again
until its usual gap has passed (each ask costs a credit)."""
import sqlite3
import unittest

from kweather.sports import recently_checked


class FakeDB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.execute("CREATE TABLE sports_meta (league TEXT PRIMARY KEY, fetched_at TEXT, "
                       "credits_left TEXT, note TEXT)")

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()


class RecheckTest(unittest.TestCase):
    def test_recent_check_counts_even_with_no_games(self):
        db = FakeDB()
        db.c.execute("INSERT INTO sports_meta VALUES (?,?,?,?)",
                     ("Women's college basketball", "2026-11-28T15:29:37+00:00", "400", None))
        self.assertTrue(recently_checked(db, "Women's college basketball", "2026-11-28T04:00:00+00:00"))
        self.assertFalse(recently_checked(db, "Women's college basketball", "2026-11-28T16:00:00+00:00"))

    def test_never_checked(self):
        self.assertFalse(recently_checked(FakeDB(), "NBA", "2026-11-28T04:00:00+00:00"))


if __name__ == "__main__":
    unittest.main()
