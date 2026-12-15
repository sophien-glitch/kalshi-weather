"""Five new outside sources, practice only (Dec 15): Kalshi trade flow, Novig, NBA referee
crews, forecaster notes and NFL usage. None of them changes Bet now."""
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from kweather import new_sources as ns
from kweather.digest import _practice_headline, render_new_sources_practice
from kweather.storage import DB

LEAGUES = [{"name": "NBA", "kalshi_series": {"KXNBAPTS": "points", "KXNBAREB": "rebounds"}},
           {"name": "NFL", "kalshi_series": {"KXNFLRECYDS": "receiving_yards", "KXNFLRSHYDS": "rushing_yards"}}]
CFG = {"props": {"leagues": LEAGUES}, "picks": {"fee_rate": 0.07},
       "new_sources": {"enabled": True, "since": "2026-12-15", "until": "2027-01-05",
                       "flow": {"min_contracts": 10}, "afd": {"offices": {"New York": "OKX"}}}}
NOW = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)
LABEL = "Marcus Hale (New York) 25+ points, Atlanta at New York, Tue 7:30 PM ET"
TICKER = "KXNBAPTS-26DEC15ATLNYK-NYKMHALE5-25"


class FakeHttp:
    def __init__(self, pages=None, jsons=None):
        self.pages, self.jsons, self.asked = pages or {}, jsons or {}, []

    def get_raw(self, url, params=None, headers=None):
        self.asked.append(url)
        if url not in self.pages:
            raise RuntimeError("not found")
        return self.pages[url].encode()

    def get_json(self, url, params=None, headers=None):
        self.asked.append(url)
        if url not in self.jsons:
            raise RuntimeError("not found")
        return self.jsons[url]


class NewSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.tmp.name, "t.db"))
        ns.setup(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def _pick(self, ticker=TICKER, side="yes", label=LABEL, price=0.7, cat="props",
              created="2026-12-15T15:00:00+00:00", result=None, pnl=None):
        self.db.x("INSERT INTO picks (category, ticker, side, label, price, created_at, result, pnl_dollars) "
                  "VALUES (?,?,?,?,?,?,?,?)", (cat, ticker, side, label, price, created, result, pnl))

    def _up(self, http=None, kalshi=None):
        return SimpleNamespace(cfg=CFG, db=self.db, http=http or FakeHttp(), kalshi=kalshi, now=NOW,
                               now_iso=NOW.isoformat(timespec="seconds"))

    # -- reading tickers and labels
    def test_ticker_day_and_prop_key(self):
        self.assertEqual(ns.ticker_day(TICKER), ("2026-12-15", "ATLNYK"))
        series = ns._series_stats(CFG)
        self.assertEqual(ns.prop_key(TICKER, LABEL, series), ("marcus hale", "points", 24.5))
        self.assertIsNone(ns.prop_key("KXNBAGAME-26DEC15ATLNYK-NYK", "New York wins", series))

    # -- 1. trade flow
    def test_flow_verdicts(self):
        buys = [{"taker_outcome_side": "yes", "count_fp": "30"}, {"taker_outcome_side": "no", "count_fp": "10"}]
        self.assertEqual(ns.flow_verdict(buys, "yes"), (0.75, "with"))
        self.assertEqual(ns.flow_verdict(buys, "no"), (0.25, "against"))
        self.assertEqual(ns.flow_verdict([{"taker_side": "yes", "count": 5}], "yes"), (None, "quiet"))
        even = [{"taker_side": "yes", "count": 10}, {"taker_side": "no", "count": 10}]
        self.assertEqual(ns.flow_verdict(even, "yes")[1], "mixed")

    # -- 2. Novig
    def test_novig_saved_and_matched(self):
        ev = {"players": {"MARCUS_HALE_1_NBA": {"name": "Marcus Hale"}}, "odds": {
            "points-MARCUS_HALE_1_NBA-game-ou-over": {
                "betTypeID": "ou", "sideID": "over", "periodID": "game", "statID": "points",
                "playerID": "MARCUS_HALE_1_NBA", "byBookmaker": {"novig": {"overUnder": "24.5", "odds": "-300"}}},
            "points-MARCUS_HALE_1_NBA-game-ou-under": {
                "betTypeID": "ou", "sideID": "under", "periodID": "game", "statID": "points",
                "playerID": "MARCUS_HALE_1_NBA", "byBookmaker": {"novig": {"overUnder": "24.5", "odds": "+300"}}}}}
        up = self._up()
        self.assertEqual(ns.save_novig(up, "NBA", [ev]), 1)
        self._pick(price=0.70)
        self.assertEqual(ns.check_novig(up), 1)
        row = self.db.q("SELECT verdict, value FROM src_check WHERE source='novig'")[0]
        self.assertEqual(row["verdict"], "higher")   # Novig ~75% vs 70c + 2c fee
        self.assertAlmostEqual(row["value"], 0.75, places=2)

    # -- 3. referee crews
    def test_refs_parsed_and_matched_to_a_game(self):
        html = ("<table><tr><th>Game</th><th>Crew Chief</th></tr>"
                "<tr><td>Atlanta @ New York</td><td>Pat Doe (#11)</td><td>Sam Roe (#22)</td>"
                "<td>Lee Poe (#33)</td><td></td></tr></table>")
        rows = ns.parse_refs(html)
        self.assertEqual(rows, [("Atlanta @ New York", "Pat Doe", ["Pat Doe", "Sam Roe", "Lee Poe"])])
        self.assertEqual(ns.game_for("ATLNYK", ["Boston @ Miami", "Atlanta @ New York"]), "Atlanta @ New York")
        self.assertIsNone(ns.game_for("ATLNYK", ["Boston @ Miami"]))
        url = "https://official.nba.com/referee-assignments/"
        up = self._up(FakeHttp(pages={url: html}))
        self.assertEqual(ns.fetch_refs(up), 1)
        self.assertEqual(ns.fetch_refs(up), 0)   # once a day
        self._pick()
        self.assertEqual(ns.check_refs(up), 1)
        self.assertEqual(self.db.q("SELECT verdict FROM src_check WHERE source='refs'")[0]["verdict"], "Pat Doe")

    def test_refs_wait_for_the_morning_post(self):
        early = datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc)   # 8 AM Eastern
        up = self._up(FakeHttp())
        up.now = early
        self.assertEqual(ns.fetch_refs(up), 0)
        self.assertEqual(up.http.asked, [])

    # -- 4. forecaster notes
    def test_afd_words(self):
        unsure, lean, words = ns.read_afd("Low confidence in highs. We went warmer than guidance today.")
        self.assertEqual((unsure, lean), (1, "warm"))
        self.assertIn("low confidence", words)
        self.assertEqual(ns.read_afd("High confidence in a dry, mild day.")[:2], (0, None))

    def test_afd_fetched_once_per_product(self):
        lst = "https://api.weather.gov/products/types/AFD/locations/OKX"
        prod = "https://api.weather.gov/products/abc"
        http = FakeHttp(jsons={lst: {"@graph": [{"id": "abc", "issuanceTime": "2026-12-15T09:00:00+00:00"}]},
                               prod: {"productText": "Forecast uncertainty is high; tricky setup."}})
        up = self._up(http)
        self.assertEqual(ns.fetch_afd(up), 1)
        self.assertEqual(ns.fetch_afd(up), 0)
        r = self.db.q("SELECT city, unsure FROM wx_afd")[0]
        self.assertEqual((r["city"], r["unsure"]), ("New York", 1))

    # -- 5. NFL usage
    def test_usage_trend(self):
        snaps = "player,week,game_type,offense_pct\n" + "".join(
            f"Joe Back,{w},REG,{p}\n" for w, p in ((1, 0.5), (2, 0.5), (3, 0.5), (4, 0.7), (5, 0.7), (6, 0.7)))
        stats = "player_display_name,week,season_type,target_share\n" + "".join(
            f"Joe Back,{w},REG,{t}\n" for w, t in ((1, 0.2), (2, 0.2), (3, 0.2), (4, 0.2), (5, 0.2), (6, 0.2)))
        use = ns.usage_from_csv(snaps, stats)["joe back"]
        row = {"snap_season": use[1], "snap_last3": use[2], "tgt_season": use[3], "tgt_last3": use[4]}
        self.assertEqual(ns.usage_verdict("yes", "rushing_yards", row)[1], "with")
        self.assertEqual(ns.usage_verdict("no", "rushing_yards", row)[1], "against")
        self.assertEqual(ns.usage_verdict("yes", "receiving_yards", row)[1], "steady")
        self.assertEqual(ns.usage_verdict("yes", "passing_yards", row)[1], "none")

    # -- the run step and the page
    def test_run_never_raises_and_reports_errors(self):
        class BadKalshi:
            def _get(self, *a, **k):
                raise RuntimeError("down")
        self._pick()
        out = ns.run(self._up(FakeHttp(), BadKalshi()))
        self.assertIsInstance(out, dict)
        self.assertEqual(out.get("flow"), 0)   # trades unreachable: the pick is left to try again
        self.assertTrue(str(out.get("refs_read", "")).startswith("error"))

    def test_run_stops_after_until(self):
        up = self._up()
        up.now = datetime(2027, 1, 7, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(ns.run(up), {"ended": "2027-01-05"})

    def test_stats_and_record_card(self):
        self._pick(result="won", pnl=0.28)
        self._pick(ticker=TICKER.replace("-25", "-30"), result="lost", pnl=-0.72)
        up = self._up()
        ns._note(self.db, "flow", {"ticker": TICKER, "side": "yes", "price": 0.7}, up.now_iso, 0.8, "with")
        ns._note(self.db, "flow", {"ticker": TICKER.replace("-25", "-30"), "side": "yes", "price": 0.7},
                 up.now_iso, 0.2, "against")
        st = ns.stats(self.db, CFG)
        self.assertEqual(st["flow"]["with"]["won"], 1)
        self.assertEqual(st["flow"]["against"]["pnl"], -0.72)
        g = {"newsrc": st}
        html = render_new_sources_practice(g, CFG)
        self.assertIn("New sources, practice only", html)
        self.assertIn("Most buying on the pick", html)
        self.assertIn("2 checks on finished picks", _practice_headline("newsrc", g))
        self.assertEqual(render_new_sources_practice(g, {"new_sources": {"enabled": False}}), "")


if __name__ == "__main__":
    unittest.main()
