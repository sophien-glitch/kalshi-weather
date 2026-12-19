"""Checks for recent games and injury news in player props: reading the NBA's
official injury report and ESPN's box scores, the hit-rate model, and how picks
change when a player is out, questionable, or has a key teammate out."""
import os
import tempfile
import unittest

from kweather import playerstats
from datetime import date, datetime, timedelta, timezone

from kweather.config import load_config
from kweather.demo import FakeHttp, demo_injury_pdf
from kweather.digest import write_digest
from kweather.pipeline import Updater
from kweather.playerstats import bucket, model_over
from kweather.sources.espn import box_rows, finished_games
from kweather.sources.nba_injury import newest_link, parse, pdf_text
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
KEYS = {"ODDS_API_KEY": "test-key-123", "SPORTSGAMEODDS_API_KEY": "props-secret-456"}

# Copied from the real report of Nov 21, 2026 (pypdf's text, joined with spaces).
REPORT = ("Injury Report: 11/21/26 08:00 PM Page 1 of 9 Game Date Game Time Matchup Team Player Name Current "
          "Status Reason 11/21/2026 01:00 (ET) MIL@PHI Milwaukee Bucks Dieng, Ousmane Out Injury/Illness - Left "
          "Finger Fracture Jones, Kam Out G League - Two- Way Philadelphia 76ers Barlow, Dominick Available "
          "Injury/Illness - Low Back Stress Reaction Youngblood, Chris Out Injury/Illness - Right Heel Contusion / "
          "Injury Report: 11/21/26 08:00 PM Page 2 of 9 Bone Bruise New York Knicks Anunoby, OG Out "
          "Injury/Illness - Left Calf Tightness Towns, Karl- Anthony Out Injury/Illness - Illness 08:00 (ET) "
          "LAC@DAL LA Clippers Clayton Jr., Walter Available Injury/Illness - Left Patellar Tendinitis de Larrea, "
          "Sergio Out Injury/Illness - Right Knee Sprain Lively II, Dereck Out Injury/Illness - Right Foot Surgery "
          "Washington, P.J. Out Injury/Illness - Illness Siakam, Pascal Questionable Injury/Illness - Left Hip "
          "Soreness / Tightness New York Knicks NOT YET SUBMITTED")


class OfficialReport(unittest.TestCase):
    def test_names_and_statuses(self):
        rows = parse(REPORT)
        self.assertEqual(rows["karl anthony towns"]["status"], "Out")
        self.assertEqual(rows["walter clayton"]["player"], "Walter Clayton Jr.")
        self.assertEqual(rows["sergio de larrea"]["status"], "Out")
        self.assertEqual(rows["dereck lively"]["reason"], "Right Foot Surgery")
        self.assertEqual(rows["p j washington"]["status"], "Out")
        self.assertEqual(rows["pascal siakam"]["status"], "Questionable")
        self.assertEqual(rows["pascal siakam"]["reason"], "Left Hip Soreness / Tightness")
        self.assertEqual(rows["chris youngblood"]["reason"], "Right Heel Contusion / Bone")
        self.assertEqual(rows["dominick barlow"]["status"], "Available")
        self.assertNotIn("new york knicks", rows)

    def test_newest_report_by_time_not_by_text(self):
        html = " ".join(f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-11-21_{t}.pdf"
                        for t in ("12_45PM", "08_00PM", "12_45AM", "09_15AM"))
        url, posted = newest_link(html)
        self.assertTrue(url.endswith("2026-11-21_08_00PM.pdf"))
        self.assertEqual(posted.hour, 20)
        # The older hourly names (no minutes) still read.
        self.assertTrue(newest_link("https://ak-static.cms.nba.com/referee/injury/Injury-Report_2025-10-26_09AM.pdf"))

    def test_pdf_text(self):
        rows = parse(pdf_text(demo_injury_pdf(date(2026, 11, 21))))
        self.assertEqual(rows["jalen cross"]["status"], "Out")
        self.assertEqual(rows["tomas rivera"]["status"], "Questionable")

    def test_status_buckets(self):
        self.assertEqual(bucket("Out"), "out")
        self.assertEqual(bucket("Doubtful"), "out")
        self.assertEqual(bucket("Injured Reserve"), "out")
        self.assertEqual(bucket("Questionable"), "questionable")
        self.assertEqual(bucket("Day-To-Day"), "questionable")
        self.assertEqual(bucket("Probable"), "probable")
        self.assertEqual(bucket("Available"), "ok")


class BoxScores(unittest.TestCase):
    def test_nba_rows(self):
        data = {"boxscore": {"players": [{"team": {"abbreviation": "MIL", "displayName": "Milwaukee Bucks"},
                                          "statistics": [{"keys": [
                                              "minutes", "points", "fieldGoalsMade-fieldGoalsAttempted",
                                              "threePointFieldGoalsMade-threePointFieldGoalsAttempted",
                                              "freeThrowsMade-freeThrowsAttempted", "rebounds", "assists"],
                                              "athletes": [
                                                  {"athlete": {"id": "1", "displayName": "Kyle Kuzma"},
                                                   "didNotPlay": False,
                                                   "stats": ["33", "12", "4-16", "2-8", "2-2", "5", "1"]},
                                                  {"athlete": {"id": "2", "displayName": "Jericho Sims"},
                                                   "didNotPlay": True, "stats": []}]}]}]}}
        rows = {r["player"]: r for r in box_rows(data, "NBA")}
        k = rows["Kyle Kuzma"]
        self.assertEqual((k["played"], k["minutes"], k["team_name"]), (1, 33, "Milwaukee Bucks"))
        self.assertEqual(k["stats"], {"points": 12, "threes": 2, "rebounds": 5, "assists": 1})
        self.assertEqual(rows["Jericho Sims"]["played"], 0)

    def test_nfl_rows_fill_missing_stats_with_zero(self):
        data = {"boxscore": {"players": [{"team": {"abbreviation": "IND", "displayName": "Indianapolis Colts"},
                                          "statistics": [
                                              {"name": "rushing", "keys": ["rushingAttempts", "rushingYards"],
                                               "athletes": [{"athlete": {"id": "9", "displayName": "Jonathan Taylor"},
                                                             "stats": ["11", "21"]}]},
                                              {"name": "receiving", "keys": ["receptions", "receivingYards",
                                                                             "receivingTargets"],
                                               "athletes": [{"athlete": {"id": "9", "displayName": "Jonathan Taylor"},
                                                             "stats": ["2", "15", "3"]}]}]}]}}
        (r,) = box_rows(data, "NFL")
        self.assertEqual(r["stats"]["rushing_yards"], 21)
        self.assertEqual(r["stats"]["receptions"], 2)
        self.assertEqual(r["stats"]["passing_yards"], 0)
        self.assertEqual(r["played"], 1)

    def test_only_finished_real_games(self):
        board = {"events": [
            {"id": "1", "date": "2026-11-21T00:30Z", "season": {"type": 2}, "status": {"type": {"completed": True}},
             "competitions": [{"competitors": []}]},
            {"id": "2", "date": "2026-11-22T00:30Z", "season": {"type": 2}, "status": {"type": {"completed": False}}},
            {"id": "3", "date": "2026-10-01T00:30Z", "season": {"type": 1}, "status": {"type": {"completed": True}}}]}
        self.assertEqual([g[0] for g in finished_games(board)], ["1"])


class Model(unittest.TestCase):
    def test_counts_and_points(self):
        # A bench player averaging under 1 assist rarely gets 2+.
        self.assertLess(model_over([0, 1, 0, 2, 1, 0, 1, 0, 1, 1, 0, 1], 1.5, "assists"), 0.25)
        # Points near the average are close to a coin flip.
        p = model_over([22, 18, 30, 25, 19, 27, 21, 24, 26, 23], 23.5, "points", 1.45)
        self.assertTrue(0.4 < p < 0.6)
        # Wild swings (more than a plain count model expects) widen the chance of a big night.
        steady = model_over([4, 5, 4, 5, 4, 5, 4, 5], 7.5, "rebounds")
        wild = model_over([1, 9, 2, 8, 0, 10, 3, 3], 7.5, "rebounds")
        self.assertGreater(wild, steady)


def run(d, http_cls=FakeHttp, hours=(0,)):
    cfg = load_config()
    cfg = dict(cfg, cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]],
               picks=dict(cfg["picks"], smaller={"enabled": False}),   # these check the full-pick bar
               props=dict(cfg["props"], no_trust=None))   # and the model's own chances, before the No trim
    db = DB(os.path.join(d, "t.db"))
    http = http_cls(NOW, cfg["cities"])
    up = None
    for h in hours:
        up = Updater(cfg, http, db, now_utc=NOW + timedelta(hours=h), environ=KEYS)
        up.run()
    return cfg, db, up


class Pipeline(unittest.TestCase):
    def test_recent_games_and_injuries_in_picks(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, db, up = run(d)
            self.assertEqual(up.problems, [])
            nba = up.counts["_props"]["leagues"]["NBA"]
            self.assertGreater(nba["stats"]["games"], 0)
            self.assertIn("NBA's official report", nba["stats"]["injuries"]["sources"][0])
            self.assertEqual(nba["with_recent_games"], nba["compared"])
            picks = {p["label"].split(" (")[0] + p["side"]: p for p in db.q("SELECT * FROM picks WHERE category='props'")}
            # No sportsbook lists the bench player: recent games, pulled toward Kalshi's price, and a
            # higher bar (10 cents), so a 20-point disagreement with Kalshi still isn't quite a pick.
            bench = db.q("SELECT * FROM evaluations WHERE label LIKE 'Neil Bench%' AND side='no'")[0]
            self.assertEqual(bench["model_version"], "props-recent-games-kalshi-v3")
            self.assertAlmostEqual(bench["prob"], 0.818, places=2)
            self.assertIn("is under 10.0¢", bench["skip_reason"])
            # The key teammate who's out is named on the other team's picks.
            hale = [p for k, p in picks.items() if k.startswith("Marcus Hale")]
            self.assertTrue(hale and all("Jalen Cross" in p["reason"] for p in hale))
            # A questionable player on a minutes limit needs a bigger gain.
            ev = db.q("""SELECT skip_reason FROM evaluations WHERE category='props' AND label LIKE 'Tomás Rivera%'
                         AND skip_reason LIKE 'expected gain%'""")
            self.assertTrue(ev and all(("9.0¢" in r["skip_reason"]) or ("12.0¢" in r["skip_reason"]) for r in ev))
            # The quarterback isn't told a receiver being out means more yards.
            nfl = playerstats.LeagueInfo(db, "NFL", dict(cfg["props"]["stats"], min_games=4), up.now)
            self.assertEqual(nfl.key_teammates_out("dante brooks", "passing_yards"), [])
            self.assertEqual(nfl.key_teammates_out("dante brooks", "receiving_yards"), ["Wade Runner"])
            with open(write_digest(db, cfg, os.path.join(d, "p.html"))[0]) as f:
                self.assertIn("Last 12 games: ", f.read())

    def test_players_listed_out_are_skipped(self):
        class HaleOut(FakeHttp):
            def _espn(self, path, params):
                out = super()._espn(path, params)
                if path.endswith("/injuries") and "/nba/" in path:
                    out["injuries"][0]["injuries"].append(
                        {"status": "Out", "shortComment": "Hale (knee) is out.",
                         "athlete": {"displayName": "Marcus Hale"}})
                return out
        with tempfile.TemporaryDirectory() as d:
            cfg, db, up = run(d, HaleOut)
            nba = up.counts["_props"]["leagues"]["NBA"]
            self.assertEqual(nba["injury_skipped"], 3)
            self.assertFalse(db.q("SELECT * FROM picks WHERE label LIKE 'Marcus Hale%'"))

    def test_box_scores_fetched_once(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config()
            stats = dict(cfg["props"]["stats"], max_box_scores_per_run=15)
            cfg = dict(cfg, props=dict(cfg["props"], stats=stats), game_day={"new_bets_live": False},
                       cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]])
            db = DB(os.path.join(d, "t.db"))
            http = FakeHttp(NOW, cfg["cities"])
            count = lambda end: len([u for u in http.calls if u.endswith(end)])
            saved = lambda: db.q("SELECT COUNT(DISTINCT game_id) n FROM player_games WHERE league='NBA'")[0]["n"]
            seen = []
            for h in range(2):
                Updater(cfg, http, db, now_utc=NOW + timedelta(hours=h), environ=KEYS).run()
                seen.append(saved())
            # 15 box scores a run: the next run fills in the rest straight away...
            self.assertEqual(seen, [15, 30])
            # ...then it looks only when the next check is due (every 110 minutes).
            boards = count("/nba/scoreboard")
            Updater(cfg, http, db, now_utc=NOW + timedelta(hours=2), environ=KEYS).run()
            self.assertEqual(count("/nba/scoreboard"), boards)
            Updater(cfg, http, db, now_utc=NOW + timedelta(hours=3), environ=KEYS).run()
            self.assertGreater(count("/nba/scoreboard"), boards)
            self.assertEqual(saved(), 30)
            # No saved game is ever asked for twice.
            self.assertEqual(count("/summary"), db.q("SELECT COUNT(DISTINCT game_id) n FROM player_games")[0]["n"])

    def test_stats_can_be_turned_off(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config()
            cfg = dict(cfg, props=dict(cfg["props"], stats={"enabled": False}), game_day={"new_bets_live": False},
                       picks=dict(cfg["picks"], college_form={"enabled": False}),   # Dec 19: saves college results
                       cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]])
            db = DB(os.path.join(d, "t.db"))
            up = Updater(cfg, FakeHttp(NOW, cfg["cities"]), db, now_utc=NOW, environ=KEYS)
            up.run()
            self.assertFalse([u for u in up.http.calls if "espn" in u or "nba.com" in u])
            self.assertNotIn("stats", up.counts["_props"]["leagues"]["NBA"])


if __name__ == "__main__":
    unittest.main()
