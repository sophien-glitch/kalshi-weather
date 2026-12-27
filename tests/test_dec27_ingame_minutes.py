"""Dec 27 (her "Yes"): each basketball player's minutes and fouls saved with every in-game moment.
Saved only: no chance, pick or page changes."""
import unittest
from types import SimpleNamespace

from kweather import ingame
from kweather.storage import DB
from tests.test_ingame import NOW, TK, WIN, Http, board, summary


def summary_with(minutes="31:30", fouls="4"):
    s = summary()
    grp = s["boxscore"]["players"][0]["statistics"][0]
    grp["keys"] = ["minutes", "points", "rebounds", "assists", "fouls"]
    grp["athletes"][0]["stats"] = [minutes, "14", "2", "5", fouls]
    return s


class Saved(unittest.TestCase):
    def make(self, db, minutes="31:30", fouls="4"):
        db.x("""INSERT INTO picks (created_at, category, ticker, side, label, prob, price)
                VALUES (?,?,?,?,?,?,?)""", ("2026-12-14T20:00:00+00:00", "props", TK, "yes", "Jalen Brunson: 20+", 0.6, 0.5))
        db.x("""INSERT INTO picks (created_at, category, ticker, side, label, prob, price)
                VALUES (?,?,?,?,?,?,?)""", ("2026-12-14T20:00:00+00:00", "sports", WIN, "yes", "New York", 0.6, 0.5))
        db.commit()
        http = Http()
        http.get_json = lambda url, params=None, headers=None: (
            board() if url.endswith("/scoreboard") else summary_with(minutes, fouls))
        return SimpleNamespace(db=db, cfg={}, http=http, problems=[], now=NOW)

    def test_minutes_and_fouls_saved_with_the_prop(self):
        db = DB(":memory:")
        up = self.make(db)
        self.assertEqual(ingame.record(up)["saved"], 2, up.problems)
        rows = {r["ticker"]: r for r in db.q("SELECT * FROM ingame_snaps")}
        self.assertAlmostEqual(rows[TK]["mins"], 31.5)
        self.assertEqual(rows[TK]["fouls"], 4)
        self.assertEqual(rows[TK]["have"], 14)          # the stat itself is unchanged
        self.assertIsNone(rows[WIN]["mins"])            # game winners have no player

    def test_plain_minutes_and_did_not_play(self):
        self.assertEqual(ingame._minutes("34"), 34.0)
        self.assertIsNone(ingame._minutes("--"))
        self.assertIsNone(ingame._minutes(""))
        db = DB(":memory:")
        up = self.make(db, minutes="--", fouls="--")
        ingame.record(up)
        r = db.q("SELECT mins, fouls FROM ingame_snaps WHERE ticker=?", (TK,))[0]
        self.assertIsNone(r["mins"])
        self.assertIsNone(r["fouls"])

    def test_older_saved_table_gets_the_new_columns(self):
        db = DB(":memory:")
        db.x("""CREATE TABLE ingame_snaps (
          ticker TEXT, side TEXT, snapped_at TEXT, kind TEXT, sport TEXT, game_id TEXT,
          period INTEGER, secs REAL, frac REAL, home_score REAL, away_score REAL,
          stat TEXT, have REAL, line REAL, chance_yes REAL, yes_bid REAL, yes_ask REAL, source TEXT,
          PRIMARY KEY (ticker, snapped_at))""")
        db.x("INSERT INTO ingame_snaps (ticker, snapped_at, chance_yes) VALUES ('OLD', '2026-12-01T00:00:00+00:00', 0.5)")
        db.commit()
        up = self.make(db)
        self.assertEqual(ingame.record(up)["saved"], 2, up.problems)
        old = db.q("SELECT mins, chance_yes FROM ingame_snaps WHERE ticker='OLD'")[0]
        self.assertIsNone(old["mins"])                  # older moments kept as they were
        self.assertEqual(old["chance_yes"], 0.5)
        self.assertEqual(db.q("SELECT fouls FROM ingame_snaps WHERE ticker=?", (TK,))[0]["fouls"], 4)

    def test_chance_is_the_same_as_before(self):
        a, b = DB(":memory:"), DB(":memory:")
        ingame.record(self.make(a))
        up = self.make(b)
        up.http = Http()                                # the old summary, with no fouls column
        ingame.record(up)
        ca = a.q("SELECT chance_yes FROM ingame_snaps WHERE ticker=?", (TK,))[0]["chance_yes"]
        cb = b.q("SELECT chance_yes FROM ingame_snaps WHERE ticker=?", (TK,))[0]["chance_yes"]
        self.assertEqual(ca, cb)


if __name__ == "__main__":
    unittest.main()
