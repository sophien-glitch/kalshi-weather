"""Checks for Game day: reading Kalshi's sports tickers, matching your open bets
to ESPN's games, and the page section that shows them."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather import gameday
from kweather.gameday_page import render_gameday
from kweather.storage import DB

NOW = datetime(2026, 11, 28, 22, 0, tzinfo=timezone.utc)


def board(*games):
    ev = []
    for gid, away, home, start in games:
        ev.append({"id": gid, "date": start, "competitions": [{"competitors": [
            {"homeAway": "away", "team": {"id": away[0], "abbreviation": away[1], "displayName": away[2],
                                         "shortDisplayName": away[2].split()[-1], "location": away[2].rsplit(" ", 1)[0]}},
            {"homeAway": "home", "team": {"id": home[0], "abbreviation": home[1], "displayName": home[2],
                                         "shortDisplayName": home[2].split()[-1], "location": home[2].rsplit(" ", 1)[0]}}]}]})
    return {"events": ev}


NBA = board(("401", ("17", "BKN", "Brooklyn Nets"), ("30", "CHA", "Charlotte Hornets"), "2026-11-29T00:00Z"),
            ("402", ("2", "BOS", "Boston Celtics"), ("18", "NY", "New York Knicks"), "2026-11-29T00:30Z"))
CBB = board(("501", ("1", "MASS", "Massachusetts Minutemen"), ("2", "AMER", "American University Eagles"),
             "2026-11-28T23:00Z"))


class FakeHttp:
    def __init__(self):
        self.calls = []

    def get_json(self, url, params=None, headers=None):
        self.calls.append((url, dict(params or {})))
        if "basketball/nba/scoreboard" in url:
            return NBA
        if "mens-college-basketball/scoreboard" in url:
            return CBB
        return {"events": []}


class Up:
    def __init__(self, db):
        self.db, self.http, self.now = db, FakeHttp(), NOW
        self.now_iso = NOW.isoformat(timespec="seconds")
        self.problems = []
        self.cfg = {"cities": []}


class Parsing(unittest.TestCase):
    def test_prop_ticker(self):
        b = gameday.parse_bet("KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "Michael Porter Jr.: 3+")
        self.assertEqual((b["kind"], b["stat"], b["line"], b["player"], b["codes"]),
                         ("prop", "threes", 3.0, "Michael Porter Jr.", "BKNCHA"))
        self.assertEqual(b["date"], date(2026, 11, 28))

    def test_winner_ticker(self):
        b = gameday.parse_bet("KXNCAAMBGAME-26NOV28MASSAMER-AMER", "American")
        self.assertEqual((b["kind"], b["code"], b["team"], b["sport"]),
                         ("winner", "AMER", "American", "basketball/mens-college-basketball"))

    def test_not_sports(self):
        self.assertIsNone(gameday.parse_bet("KXPRES-28-DEM", "Democrats"))

    def test_codes_with_aliases(self):
        self.assertTrue(gameday.codes_match("BOSNYK", "BOS", "NY"))
        self.assertTrue(gameday.codes_match("BKNCHA", "BKN", "CHA"))
        self.assertFalse(gameday.codes_match("BKNCHA", "CHA", "BKN"))

    def test_names(self):
        self.assertEqual(gameday.name_key("Moussa Diabaté"), gameday.name_key("Moussa Diabate"))
        self.assertEqual(gameday.name_key("Michael Porter Jr."), "michael porter")


class Matching(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = DB(os.path.join(self.d, "t.db"))
        gameday.setup(self.db)

    def bet(self, key, ticker, side, label, price, n, status="open", pick=0):
        self.db.x("""INSERT INTO bet_results (key, source, ticker, side, label, price, contracts, status, followed_pick)
                     VALUES (?,?,?,?,?,?,?,?,?)""", (key, "account", ticker, side, label, price, n, status, pick))

    def test_refresh_matches_bets_to_games(self):
        self.bet("a", "KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "no", "Michael Porter Jr.: 3+", 0.41, 3, pick=1)
        self.bet("b", "KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-25", "yes", "Jaylen Brown: 25+", 0.55, 1)
        self.bet("c", "KXNCAAMBGAME-26NOV28MASSAMER-AMER", "yes", "American", 0.62, 2)
        self.bet("d", "KXNBAREB-26NOV28LALDEN-LALX-9", "yes", "Nobody: 9+", 0.40, 1)
        self.bet("e", "KXPRES-28-DEM", "yes", "Democrats", 0.50, 1)
        self.bet("f", "KXNBAAST-26NOV27BKNCHA-BKNX-5", "yes", "Old: 5+", 0.40, 1, status="won")
        up = Up(self.db)
        counts = gameday.refresh(up)
        self.assertEqual(counts["bets"], 3)
        self.assertEqual(counts["unmatched"], 1)
        data = gameday.load(self.db)
        by = {b["tk"]: b for b in data["bets"]}
        porter = by["KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3"]
        self.assertEqual((porter["game"], porter["n"], porter["paid"], porter["pick"]),
                         ("basketball/nba|401", 3.0, 0.41, 1))
        self.assertEqual(by["KXNCAAMBGAME-26NOV28MASSAMER-AMER"]["mine"], "home")
        self.assertEqual({g["key"] for g in data["games"]},
                         {"basketball/nba|401", "basketball/nba|402", "basketball/mens-college-basketball|501"})
        # Men's college basketball needs ESPN's Division I group, or the board lists almost nothing.
        cbb = [p for u, p in up.http.calls if "mens-college" in u]
        self.assertEqual(cbb[0]["groups"], "50")

    def test_if_sold_counts_the_buy_fee_like_my_bets(self):
        # Dec 15: Xavier, 1 share at 62c. Game day left out the 2c buy fee that My bets counts.
        self.bet("x", "KXNCAAMBGAME-26NOV28MASSAMER-AMER", "yes", "American", 0.62, 1)
        self.db.x("UPDATE bet_results SET fees=0.02 WHERE key='x'")
        gameday.refresh(Up(self.db))
        b = gameday.load(self.db)["bets"][0]
        self.assertAlmostEqual(b["bfee"], 0.02)
        sell_fee = 0.02   # Kalshi's fee on 1 share at 45c, rounded up to the cent
        self.assertAlmostEqual(round((0.45 - sell_fee - b["paid"] - b["bfee"]) * b["n"], 2), -0.21)

    def test_player_bet_knows_its_team(self):
        from kweather.sources.sgo import norm_name
        self.db.x("""INSERT INTO player_games (league, game_id, game_date, player_id, player, norm, team, team_name)
                     VALUES ('NBA','g1','2026-11-26','p1','Michael Porter Jr.',?,'BKN','Brooklyn Nets')""",
                  (norm_name("Michael Porter Jr."),))
        self.bet("a", "KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "no", "Michael Porter Jr.: 3+", 0.41, 3)
        self.bet("b", "KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-25", "yes", "Jaylen Brown: 25+", 0.55, 1)
        gameday.refresh(Up(self.db))
        by = {b["tk"]: b for b in gameday.load(self.db)["bets"]}
        self.assertEqual(by["KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3"]["mine"], "away")   # Nets are the away team
        self.assertIsNone(by["KXNBAPTS-26NOV28BOSNYK-BOSJBROWN7-25"]["mine"])          # no box score yet: the live one fills it in

    def test_waiting_order_counts(self):
        self.db.x("""INSERT INTO waiting_orders (ticker, title, side, action, price, remaining)
                     VALUES (?,?,?,?,?,?)""", ("KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "x", "no", "buy", 0.40, 2))
        self.db.x("INSERT INTO bet_markets (ticker, label) VALUES (?,?)",
                  ("KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "Michael Porter Jr.: 3+"))
        gameday.refresh(Up(self.db))
        b = gameday.load(self.db)["bets"][0]
        self.assertEqual((b["n"], b["wait"], b["player"]), (0, 2.0, "Michael Porter Jr."))

    def test_twin_listing_and_unnamed_order_still_show(self):
        # Dec 10: props on Kalshi's twin listing (KXNBAPTSPROT) and a waiting order with no
        # label used to drop off Game day without a word.
        self.bet("a", "KXNBAPTSPROT-26NOV28BOSNYK-BOSJBROWN7-25", "yes", "Jaylen Brown: 25+", 0.55, 1)
        self.db.x("""INSERT INTO waiting_orders (ticker, title, side, action, price, remaining)
                     VALUES (?,?,?,?,?,?)""", ("KXNBA3PTPROT-26NOV28BKNCHA-BKNMPORTER17-3", "", "no", "buy", 0.40, 1))
        self.bet("c", "KXNBASTLPROT-26NOV28BKNCHA-BKNX-2", "yes", "Someone: 2+", 0.30, 1)
        counts = gameday.refresh(Up(self.db))
        data = gameday.load(self.db)
        by = {b["tk"]: b for b in data["bets"]}
        brown = by["KXNBAPTSPROT-26NOV28BOSNYK-BOSJBROWN7-25"]
        self.assertEqual((brown["game"], brown["player"], brown["stat"]), ("basketball/nba|402", "Jaylen Brown", "points"))
        porter = by["KXNBA3PTPROT-26NOV28BKNCHA-BKNMPORTER17-3"]
        self.assertEqual((porter["game"], porter["player"], porter["wait"]), ("basketball/nba|401", "M Porter", 1.0))
        # A sports bet the app can't read yet is listed, never dropped.
        self.assertEqual([u["tk"] for u in data["unmatched"]], ["KXNBASTLPROT-26NOV28BKNCHA-BKNX-2"])
        self.assertEqual(counts["bets"], 2)

    def test_player_from_order_title_or_ticker(self):
        self.assertEqual(gameday._label_player("Will he? (Rhamondre Stevenson: 5+)"), "Rhamondre Stevenson")
        self.assertEqual(gameday._label_player("No colon here"), "")
        self.assertEqual(gameday._ticker_player("NERSTEVENSON38", "MINNE"), "R Stevenson")
        self.assertEqual(gameday._ticker_player("CHACWHITE3", "BKNCHA"), "C White")

    def test_combo_legs(self):
        combo = "KXMVENBASINGLEGAME-S2026ABC-1"
        self.bet("k", combo, "yes", "yes Michael Porter Jr.: 3+,yes American", 0.20, 1)
        gameday.save_combo_legs(self.db, {combo: {"_mine": True, "legs": [
            {"market_ticker": "KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "side": "yes", "event_ticker": "e1"},
            {"market_ticker": "KXNCAAMBGAME-26NOV28MASSAMER-AMER", "side": "yes", "event_ticker": "e2"}]}},
            {"KXNCAAMBGAME-26NOV28MASSAMER-AMER": {"label": "American"},
             "KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3": {"label": "Michael Porter Jr.: 3+"}}, NOW.isoformat())
        gameday.refresh(Up(self.db))
        data = gameday.load(self.db)
        self.assertEqual(len(data["combos"]), 1)
        legs = data["combos"][0]["legs"]
        self.assertEqual([l["kind"] for l in legs], ["prop", "winner"])
        self.assertTrue(all(l["game"] for l in legs))


class Page(unittest.TestCase):
    def test_empty(self):
        h = render_gameday({"gameday": None})
        self.assertIn("No games with your bets right now", h)
        self.assertNotIn("gddata", h)

    def test_data_is_escaped(self):
        h = render_gameday({"gameday": {"bets": [{"label": "</script><b>x"}], "games": []}})
        self.assertNotIn("</script><b>", h)
        blob = h.split("id='gddata'>")[1].split("</script>")[0]
        self.assertEqual(json.loads(blob)["bets"][0]["label"], "</script><b>x")


if __name__ == "__main__":
    unittest.main()


class Grouping(unittest.TestCase):
    def test_bets_on_one_game_sit_together(self):
        from kweather.digest import _game_rows
        g = {"run": {"started_at": "2026-11-28T20:00:00+00:00"},
             "game_names": {"26NOV28BKNCHA": "Brooklyn at Charlotte"},
             "starts": {"KXNBAGAME-26NOV28BKNCHA-CHA": "2026-11-29T00:00:00Z",
                        "KXNBAGAME-26NOV28BOSNYK-NYK": "2026-11-28T23:30:00Z"}}
        rows = [{"ticker": "KXNBAPTS-26NOV28BKNCHA-CHALBALL-25", "contracts": 1},
                {"ticker": "KXHIGHCHI-26NOV28-T44", "contracts": 2},
                {"ticker": "KXNBA3PT-26NOV28BOSNYK-BOSJBROWN7-3", "contracts": 1},
                {"ticker": "KXNBA3PT-26NOV28BKNCHA-BKNMPORTER17-3", "contracts": 3}]
        html = _game_rows(g, rows, lambda r: f"[{r['ticker']}]", None)
        heads = [h.split("<")[0] for h in html.split("<div class='tgrp tgame'>")[1:]]
        self.assertTrue(heads[0].startswith("BOS at NYK · Sat 6:30 PM"))
        self.assertTrue(heads[1].startswith("Brooklyn at Charlotte · Sat 7:00 PM"))
        order = [t for t in html.split("[")[1:]]
        self.assertTrue(order[1].startswith("KXNBA3PT-26NOV28BKNCHA") and order[2].startswith("KXNBAPTS-26NOV28BKNCHA"))
        self.assertIn("Other bets", html)
        self.assertTrue(order[3].startswith("KXHIGHCHI"))
