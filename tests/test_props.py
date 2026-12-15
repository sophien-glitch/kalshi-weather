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

    def test_alternate_lines_priced_at_their_own_number(self):
        from kweather.sources.sgo import power_k
        pid = "MARCUS_HALE_1_NFL"
        ev = {"players": {pid: {"name": "Marcus Hale"}}, "odds": {}}
        ev["odds"].update(odd("receiving_yards", pid, "over", {"a": ("-110", "52.5"), "b": ("-115", "52.5")}))
        ev["odds"].update(odd("receiving_yards", pid, "under", {"a": ("-110", "52.5"), "b": ("-105", "52.5")}))
        over = ev["odds"]["receiving_yards-MARCUS_HALE_1_NFL-game-ou-over"]["byBookmaker"]
        under = ev["odds"]["receiving_yards-MARCUS_HALE_1_NFL-game-ou-under"]["byBookmaker"]
        over["a"]["altLines"] = [{"odds": "+250", "overUnder": "79.5", "available": True},
                                 {"odds": "-400", "overUnder": "29.5", "available": True},
                                 {"odds": "+900", "overUnder": "99.5", "available": False},   # off the board
                                 {"odds": "-140", "overUnder": "52.5", "available": True}]   # same as main: ignored
        over["b"]["altLines"] = [{"odds": "-150", "overUnder": "39.5", "available": True}]
        under["b"]["altLines"] = [{"odds": "+120", "overUnder": "39.5", "available": True}]
        # Without asking for them, nothing changes.
        self.assertEqual(len(prop_lines(ev)), 2)
        lines, _, alt = prop_lines(ev, alts=True)
        key = ("marcus hale", "receiving yards", 79.5)
        if key not in lines:   # stat names are normalized; find the one that came back
            key = next(k for k in lines if k[2] == 79.5)
        stat = key[1]
        self.assertEqual(alt, {(key[0], stat, 79.5), (key[0], stat, 29.5), (key[0], stat, 39.5)})
        self.assertNotIn((key[0], stat, 99.5), lines)
        # Over only: the cut comes off with the power that clears book a's main line.
        k = power_k(110 / 210, 110 / 210)
        self.assertAlmostEqual(lines[key][0], (100 / 350) ** k)
        self.assertLess(lines[key][0], 100 / 350)                     # some of the cut is gone
        self.assertEqual(lines[key][1], 1)
        # Both sides priced: scaled to 100% like a main line.
        po, pu = 150 / 250, 100 / 220
        self.assertAlmostEqual(lines[(key[0], stat, 39.5)][0], po / (po + pu))
        # The main line is untouched and isn't marked as alternate.
        self.assertNotIn((key[0], stat, 52.5), alt)
        self.assertEqual(lines[(key[0], stat, 52.5)][1], 2)

    def test_power_cut(self):
        from kweather.sources.sgo import power_k
        k = power_k(0.55, 0.50)
        self.assertGreater(k, 1)
        self.assertAlmostEqual(0.55 ** k + 0.50 ** k, 1, places=6)
        self.assertEqual(power_k(0.5, 0.5), 1.0)

    def test_key_goes_in_a_header_only(self):
        class S:
            def get_json(self, url, params=None, headers=None):
                self.url, self.params, self.headers = url, params, headers
                return {"data": [], "nextCursor": None}
        s = S()
        fetch_events(s, "secret-abc", "NBA", "a", "b")
        self.assertEqual(s.headers, {"x-api-key": "secret-abc"})
        self.assertEqual(s.params["includeAltLines"], "true")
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

    def test_alternate_line_used_at_kalshis_exact_rung(self):
        """One book's own 30+ points price beats stretching the 24.5 line with a bell curve."""
        orig = FakeHttp._sgo

        def with_alt(self, params, headers):
            out = orig(self, params, headers)
            for ev in out["data"]:
                for oid, o in ev["odds"].items():
                    if oid.startswith("points-MARCUS_HALE") and oid.endswith("-over"):
                        o["byBookmaker"]["fanduel"]["altLines"] = [
                            {"odds": "+300", "overUnder": "29.5", "available": True}]
            return out
        FakeHttp._sgo = with_alt
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg, db, up = run(d, KEYS)
                row = db.q("SELECT * FROM props_lines WHERE line=29.5")
                self.assertEqual([(r["books"], r["alt"]) for r in row], [(1, 1)])
                self.assertEqual(db.q("SELECT alt FROM props_lines WHERE line=24.5")[0]["alt"], 0)
                ev = db.q("SELECT * FROM evaluations WHERE ticker LIKE '%HALE-30'")
                self.assertTrue(ev)
                self.assertEqual({e["model_version"] for e in ev}, {"sportsbook-props-alt-v1"})
                self.assertTrue(all(abs(e["prob"] - (0.25 if e["side"] == "yes" else 0.75)) < 0.1
                                    for e in ev))
                # The 20+ rung has no alternate price, so it's still stretched from 24.5.
                low = db.q("SELECT model_version FROM evaluations WHERE ticker LIKE '%HALE-20'")
                self.assertTrue(low and all("estimate" in r["model_version"] for r in low))
        finally:
            FakeHttp._sgo = orig

    def test_cut_pick_is_logged_as_practice_only(self):
        """A No the stretched main line likes but the book's own far-line price doesn't is kept
        off the picks and logged in cut_practice, at the price it would have cost."""
        orig = FakeHttp._sgo

        def with_alt(self, params, headers):
            out = orig(self, params, headers)
            for ev in out["data"]:
                for oid, o in ev["odds"].items():
                    if oid.startswith("rebounds-") and oid.endswith("-over"):
                        o["byBookmaker"]["fanduel"]["altLines"] = [
                            {"odds": "+240", "overUnder": "11.5", "available": True}]
            return out
        FakeHttp._sgo = with_alt
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg = load_config()
                cfg = dict(cfg, props=dict(cfg["props"], stats={"enabled": False}),
                           cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]],
                           picks=dict(cfg["picks"], smaller=dict(cfg["picks"]["smaller"], min_ev_cents=0.3,
                                                                  enabled=False)))
                db = DB(os.path.join(d, "t.db"))
                up = Updater(cfg, FakeHttp(NOW, cfg["cities"]), db, now_utc=NOW, environ=KEYS)
                up.run()
                cut = db.q("SELECT * FROM cut_practice")
                self.assertEqual([(r["ticker"].split("-")[-1], r["side"], r["kind"]) for r in cut],
                                 [("12", "no", "smaller")])
                self.assertAlmostEqual(cut[0]["price"], 0.72)
                self.assertFalse(db.q("SELECT 1 FROM picks WHERE ticker=?", (cut[0]["ticker"],)))
                ev = db.q("SELECT model_version FROM evaluations WHERE ticker=?", (cut[0]["ticker"],))
                self.assertEqual({r["model_version"] for r in ev}, {"sportsbook-props-alt-v1"})
                # Once that kind has beaten its price for two weeks, it's priced the old way again.
                db3 = DB(os.path.join(d, "t3.db"))
                from kweather.props import CUT_SCHEMA
                db3.x(CUT_SCHEMA)
                for i in range(30):
                    db3.x("""INSERT INTO cut_practice (ticker, side, market_date, price, fee, result, pnl_dollars)
                               VALUES (?,?,?,?,?,?,?)""", (f"KXNBAREB-26NOV01AAABBB-AAAP{i}-10", "no",
                                                              f"2026-11-{1 + i % 15:02d}", 0.8, 0.01, "won", 0.19))
                # Dec 15, her rule: 100+ picks over 3 weeks, and nothing goes back until she says so.
                from kweather.closing import cut_met, cut_ready
                self.assertEqual(cut_met(db3, cfg), {})
                back = dict(cfg, picks=dict(cfg["picks"], cut_practice=dict(cfg["picks"]["cut_practice"],
                                                                            min_picks=30, min_days=14)))
                self.assertTrue(cut_met(db3, back))
                self.assertEqual(cut_ready(db3, back), {})       # met, but waits for her (auto_back off)
                back["picks"]["cut_practice"]["auto_back"] = True
                Updater(back, FakeHttp(NOW, cfg["cities"]), db3, now_utc=NOW, environ=KEYS).run()
                ev3 = db3.q("SELECT model_version FROM evaluations WHERE ticker=?", (cut[0]["ticker"],))
                self.assertEqual({r["model_version"] for r in ev3}, {"sportsbook-props-estimate-v1"})
                self.assertFalse(db3.q("SELECT 1 FROM cut_practice WHERE ticker=?", (cut[0]["ticker"],)))
                # Turned off, nothing is logged.
                cfg2 = dict(cfg, picks=dict(cfg["picks"], cut_practice={"enabled": False}))
                db2 = DB(os.path.join(d, "t2.db"))
                Updater(cfg2, FakeHttp(NOW, cfg["cities"]), db2, now_utc=NOW, environ=KEYS).run()
                self.assertFalse(db2.q("SELECT name FROM sqlite_master WHERE name='cut_practice'")
                                 and db2.q("SELECT * FROM cut_practice"))
        finally:
            FakeHttp._sgo = orig

    def test_cut_pick_that_clears_the_full_bar_doesnt_stop_props(self):
        """Nov 30: a cut No whose stretched price cleared the full-pick bar crashed every prop
        pick for the run (it was described with the weather wording, which needs a city)."""
        orig = FakeHttp._sgo

        def with_alt(self, params, headers):
            out = orig(self, params, headers)
            for ev in out["data"]:
                for oid, o in ev["odds"].items():
                    if oid.startswith("rebounds-") and oid.endswith("-over"):
                        o["byBookmaker"]["fanduel"]["altLines"] = [
                            {"odds": "+240", "overUnder": "11.5", "available": True}]
            return out
        FakeHttp._sgo = with_alt
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg = load_config()
                cfg = dict(cfg, props=dict(cfg["props"], stats={"enabled": False}, estimate_min_ev_cents=0.3),
                           cities=[dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]],
                           picks=dict(cfg["picks"], smaller=dict(cfg["picks"]["smaller"], min_ev_cents=0.3,
                                                                  enabled=False)))
                db = DB(os.path.join(d, "t.db"))
                up = Updater(cfg, FakeHttp(NOW, cfg["cities"]), db, now_utc=NOW, environ=KEYS)
                up.run()
                self.assertFalse([p for p in up.problems if "Player props" in p])
                cut = db.q("SELECT * FROM cut_practice")
                self.assertEqual([(r["ticker"].split("-")[-1], r["kind"]) for r in cut], [("12", "pick")])
                self.assertTrue(db.q("SELECT 1 FROM evaluations WHERE category='props'"))
        finally:
            FakeHttp._sgo = orig

    def test_every_league_gets_the_real_odds_key(self):
        """Nov 30: a loop variable named `key` replaced the odds key, so the second league's read failed."""
        orig = FakeHttp._sgo
        seen = []

        def record(self, params, headers):
            seen.append((params.get("leagueID"), headers.get("x-api-key")))
            return orig(self, params, headers)
        FakeHttp._sgo = record
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg, db, up = run(d, KEYS)
        finally:
            FakeHttp._sgo = orig
        self.assertGreater(len({lg for lg, _ in seen}), 1)
        self.assertTrue(all(isinstance(k, str) for _, k in seen), seen)
        self.assertFalse([p for p in up.problems if "props: sportsbook odds unavailable" in p])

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
