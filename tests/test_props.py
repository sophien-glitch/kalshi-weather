"""Checks for player props: reading the sportsbooks' over/under lines, matching
Kalshi's "N+" rungs only at the exact same line, and staying off with no key."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from kweather.config import load_config
from kweather.demo import FakeHttp
from kweather.digest import write_digest
from kweather.pipeline import Updater
from kweather.props import kalshi_player
from kweather.sources.sgo import american_to_prob, fetch_events, norm_name, prop_lines
from kweather.storage import DB

NOW = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
KEYS = {"ODDS_API_KEY": "test-key-123", "SPORTSGAMEODDS_API_KEY": "props-secret-456"}


def run(d, environ, days=1, stats=False, per_player=None):
    cfg = load_config()
    if per_player:
        cfg = dict(cfg, props=dict(cfg["props"], max_picks_per_player=per_player))
    if not stats:  # these checks are about the sportsbook lines alone
        cfg = dict(cfg, props=dict(cfg["props"], stats={"enabled": False}))
    cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in cfg["cities"]]
    cfg = dict(cfg, cities=cities, picks=dict(cfg["picks"], smaller={"enabled": False}))
    db = DB(os.path.join(d, "t.db"))
    up = None
    for when in [NOW - timedelta(days=i) for i in range(days - 1, -1, -1)]:
        up = Updater(cfg, FakeHttp(when, cities), db, now_utc=when, environ=environ)
        up.run()
    return cfg, db, up


def odd(stat, pid, side, books, fair_line=None):
    base = f"{stat}-{pid}-game-ou"
    other = "under" if side == "over" else "over"
    return {f"{base}-{side}": {
        "oddID": f"{base}-{side}", "opposingOddID": f"{base}-{other}", "statID": stat,
        "statEntityID": pid, "playerID": pid, "periodID": "game", "betTypeID": "ou", "sideID": side,
        "fairOverUnder": fair_line, "fairOdds": "-110" if fair_line else None,
        "byBookmaker": {b: {"odds": o, "overUnder": ln, "available": True} for b, (o, ln) in books.items()}}}


class Reading(unittest.TestCase):
    def test_odds_and_names(self):
        self.assertAlmostEqual(american_to_prob("-110"), 110 / 210)
        self.assertAlmostEqual(american_to_prob("+150"), 0.4)
        self.assertIsNone(american_to_prob("x"))
        self.assertEqual(norm_name("Tomás Rivera Jr."), "tomas rivera")
        self.assertEqual(norm_name("Shai Gilgeous-Alexander"), "shai gilgeous alexander")
        self.assertEqual(kalshi_player({"title": "Collin Gillespie: 5+ points"}), "Collin Gillespie")
        self.assertEqual(kalshi_player({"title": "Who wins?"}), "")

    def test_cut_removed_per_book_and_lines_kept_apart(self):
        pid = "MARCUS_HALE_1_NBA"
        ev = {"players": {pid: {"name": "Marcus Hale"}}, "status": {"startsAt": "2026-11-21T00:20:00Z"}, "odds": {}}
        ev["odds"].update(odd("points", pid, "over", {"a": ("-120", "24.5"), "b": ("-110", "25.5")}, "24.5"))
        ev["odds"].update(odd("points", pid, "under", {"a": ("+100", "24.5"), "b": ("-110", "25.5")}))
        lines, start = prop_lines(ev)
        p, n = lines[("marcus hale", "points", 24.5)]
        po, pu = 120 / 220, 0.5
        self.assertAlmostEqual(p, po / (po + pu))
        self.assertEqual(n, 1)
        self.assertEqual(lines[("marcus hale", "points", 25.5)], (0.5, 1))
        self.assertEqual(start.hour, 0)

    def test_book_with_mismatched_lines_is_skipped(self):
        pid = "X_1_NBA"
        ev = {"players": {pid: {"name": "X"}}, "odds": {}}
        ev["odds"].update(odd("points", pid, "over", {"a": ("-110", "24.5")}))
        ev["odds"].update(odd("points", pid, "under", {"a": ("-110", "23.5")}))
        self.assertEqual(prop_lines(ev)[0], {})

    def test_key_goes_in_a_header_only(self):
        class S:
            def get_json(self, url, params=None, headers=None):
                self.url, self.params, self.headers = url, params, headers
                return {"data": [], "nextCursor": None}
        s = S()
        fetch_events(s, "secret-abc", "NBA", "a", "b")
        self.assertEqual(s.headers, {"x-api-key": "secret-abc"})
        self.assertNotIn("secret-abc", s.url + str(s.params))


class Estimates(unittest.TestCase):
    def test_stretching_a_line(self):
        from kweather.props import estimate_over
        p, d = estimate_over(24.5, 0.5, 24.5, 1.45)
        self.assertAlmostEqual(p, 0.5, places=6)
        self.assertEqual(d, 0)
        lo, _ = estimate_over(24.5, 0.5, 19.5, 1.45)
        hi, far = estimate_over(24.5, 0.5, 29.5, 1.45)
        self.assertGreater(lo, 0.7)
        self.assertLess(hi, 0.3)
        self.assertGreater(far, 0.5)

    def test_no_guess_from_placeholder_or_tiny_lines(self):
        from kweather.props import estimate_over, nearby_line, too_far_from_kalshi
        # Saturday's Neemias Queta pick: the only assists line was the odds site's own
        # 0.5 at 50%, with no book behind it, stretched to Kalshi's 2+ as an 8% chance.
        queta = [{"line": 0.5, "p_over": 0.5, "books": 0}]
        self.assertLess(estimate_over(0.5, 0.5, 1.5, 1.0)[0], 0.1)
        self.assertIsNone(nearby_line(queta, 1.5, 2, 2.5))
        # A real book line that's too small to stretch from is skipped too.
        self.assertIsNone(nearby_line([{"line": 1.5, "p_over": 0.4, "books": 5}], 2.5, 2, 2.5))
        # A real, bigger line is used, closest first.
        rows = [{"line": 6.5, "p_over": 0.5, "books": 4}, {"line": 9.5, "p_over": 0.3, "books": 3}]
        self.assertEqual(nearby_line(rows, 7.5, 2, 2.5)["line"], 6.5)
        # And a guess far from Kalshi's price is dropped.
        self.assertTrue(too_far_from_kalshi(0.08, {"yes_bid": 0.62, "yes_ask": 0.66}, 0.25))
        self.assertFalse(too_far_from_kalshi(0.55, {"yes_bid": 0.62, "yes_ask": 0.66}, 0.25))
        self.assertFalse(too_far_from_kalshi(0.55, {"yes_bid": None, "yes_ask": 0.66}, 0.25))

    def test_player_team(self):
        from kweather.props import player_team
        codes = {"PHX": "Phoenix", "UTA": "Utah"}
        self.assertEqual(player_team("KXNBAPTS-26NOV20PHXUTA-PHXCGILLESPIE12-5", codes), "Phoenix")
        self.assertEqual(player_team("KXNBAPTS-26NOV20PHXUTA-UTALMARKKANEN23-25", codes), "Utah")
        self.assertIsNone(player_team("KXNBAPTS-26NOV20PHXUTA", codes))

    def test_estimates_can_be_turned_off(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config()
            cfg = dict(cfg, props=dict(cfg["props"], estimate_nearby=False, stats={"enabled": False}),
                       cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]])
            db = DB(os.path.join(d, "t.db"))
            up = Updater(cfg, FakeHttp(NOW, cfg["cities"]), db, now_utc=NOW, environ=KEYS)
            up.run()
            nba = up.counts["_props"]["leagues"]["NBA"]
            # Only the rung at the books' exact line is compared (Neil Bench has no book line at all).
            self.assertEqual(nba["compared"] * 3, nba["markets"] - 1)


class Pipeline(unittest.TestCase):
    def test_props_picks_with_a_key(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, db, up = run(d, KEYS)
            c = up.counts["_props"]
            self.assertTrue(c["key"])
            nba = c["leagues"]["NBA"]
            # Each made-up player has 3 rungs: one at the books' line, two stretched from it.
            # Neil Bench, a bench player, has no book line and isn't priced without recent games.
            self.assertEqual(nba["compared"], nba["markets"] - 1)
            self.assertEqual(nba["estimated"] * 3, (nba["markets"] - 1) * 2)
            picks = db.q("SELECT * FROM picks WHERE category='props'")
            self.assertEqual({p["side"] for p in picks}, {"yes"})
            self.assertTrue(all("Marcus Hale" in p["label"] for p in picks))
            self.assertEqual(len(picks), 1)   # one pick per player per game, at the books' own line
            self.assertTrue(db.q("SELECT 1 FROM evaluations WHERE skip_reason LIKE 'already a pick on Marcus Hale%'"))
            exact = [p for p in picks if p["model_version"] == "sportsbook-props-v1"]
            self.assertTrue(exact and all(abs(p["prob"] - 0.55) < 0.02 for p in exact))
            # The team and the game are in the label, so the bet can be found on Kalshi.
            self.assertTrue(all("(New York)" in p["label"] and "Atlanta at New York" in p["label"]
                                for p in picks))
            # The odds are reused within odds_every_hours, not fetched every run.
            sgo_calls = [u for u in up.http.calls if "sportsgameodds" in u]
            Updater(cfg, up.http, db, now_utc=NOW + timedelta(hours=1), environ=KEYS).run()
            self.assertEqual(len([u for u in up.http.calls if "sportsgameodds" in u]), len(sgo_calls))
            self.assertEqual(len(db.q("SELECT * FROM picks WHERE category='props'")), 1)   # still one
            path, _ = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            self.assertNotIn("Closest player bets", page)   # cut from the page; still logged
            self.assertIn("Marcus Hale (New York): 25+ points", page)
            self.assertNotIn("props-secret-456", page)

    def test_more_than_one_per_player_when_set(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, db, up = run(d, KEYS, per_player=3)
            self.assertGreater(len(db.q("SELECT * FROM picks WHERE category='props'")), 1)

    def test_no_key_no_props(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, db, up = run(d, {"ODDS_API_KEY": "test-key-123"})
            self.assertFalse(up.counts["_props"]["key"])
            self.assertEqual(db.q("SELECT COUNT(*) n FROM picks WHERE category='props'")[0]["n"], 0)
            self.assertFalse([u for u in up.http.calls if "sportsgameodds" in u])
            page = open(write_digest(db, cfg, os.path.join(d, "p.html"))[0]).read()
            self.assertIn("Player props are off", page)


if __name__ == "__main__":
    unittest.main()
