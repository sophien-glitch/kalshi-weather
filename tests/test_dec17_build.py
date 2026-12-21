"""Dec 17 build (her yes to all 5, then to Reflect): thin-day picks under their own kind,
merged small kinds and their spans, basketball favorites during the game (practice), Reflect."""
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace

from kweather import ingame_fav
from kweather.digest import (_cents_move, _fold_practice, _game_day, _picks_move, _span_words,
                             render_ingame_fav_practice, render_reflect)
from kweather.learning import (_price_floor_groups, health_kind, kind_name, merge_key, pick_group,
                               siblings, span_of)
from kweather.settle import settle_pending
from kweather.storage import DB
from tests.test_ingame import board

NOW = datetime(2026, 12, 15, 1, 30, tzinfo=timezone.utc)   # 8:30 PM ET Dec 14
WIN = "KXNBAGAME-26DEC14ATLNYK-NYK"


class Kinds(unittest.TestCase):
    def test_merged_kinds_and_names(self):
        self.assertEqual(merge_key("props|KXNFLRSHYDS|no"), "props|KXNFLYDS|no")
        self.assertEqual(merge_key("props|KXNBAAST|no"), "props|KXNBAREBAST|no")
        self.assertEqual(merge_key("sports|KXNCAAMBGAME"), "sports|KXBBGAME")
        self.assertEqual(merge_key("props|KXNBAPTS|yes"), "props|KXNBAPTS|yes")
        self.assertEqual(kind_name("props|KXNFLYDS|no"), "NFL yards and catches No")
        self.assertEqual(kind_name("sports|KXBBGAME"), "Basketball game winners")
        self.assertIn("KXNFLRECYDS", siblings("KXNFLRSHYDS"))

    def test_thin_day_pick_counts_under_its_own_kind(self):
        row = {"category": "props", "ticker": "KXNBA3PT-26DEC14ATLNYK-X-2", "side": "no", "tier": "smaller",
               "market_date": "2026-12-14"}
        self.assertEqual(pick_group(row), health_kind(row))
        self.assertEqual(pick_group(row), "props|KXNBA3PT|no")

    def test_spans(self):
        self.assertEqual(span_of("Basketball game winners"), "6w")
        self.assertEqual(span_of("NHL game winners"), "all")
        self.assertIsNone(span_of("NBA points Yes"))
        self.assertEqual(_span_words({"span": "6w"}), "last 6 weeks")
        self.assertTrue(_span_words({"span": "all", "first": "2026-11-22"}).startswith("every pick since"))

    def test_price_floor_group_has_no_row(self):
        cfg = {"picks": {"practice_only": {"no_series_from_cents": {"KXNFLREC": 70}}}}
        self.assertEqual(_price_floor_groups(cfg), {"NFL receptions No at 70¢+"})


class Http:
    def get_json(self, url, params=None, headers=None):
        return board()


class Favorites(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.up = SimpleNamespace(db=self.db, cfg={}, http=Http(), problems=[], now=NOW)

    def snap(self, ask, ticker=WIN, at="2026-12-15T01:25:00+00:00"):
        self.db.x("""INSERT INTO market_snapshots (fetched_at, category, series, ticker, market_date, label, yes_ask)
                     VALUES (?,?,?,?,?,?,?)""", (at, "sports", ticker.split("-")[0], ticker, "2026-12-14",
                                                 "New York", ask))
        self.db.commit()

    def test_logs_once_in_band_while_live(self):
        self.snap(0.89)
        self.assertEqual(ingame_fav.record(self.up)["logged"], 1, self.up.problems)
        self.snap(0.90, at="2026-12-15T01:28:00+00:00")
        self.assertEqual(ingame_fav.record(self.up)["logged"], 0)   # first moment only
        r = self.db.q("SELECT * FROM ingame_fav")[0]
        self.assertEqual((r["side"], r["price"]), ("yes", 0.89))

    def test_skips_out_of_band_and_not_live(self):
        self.snap(0.95)
        self.assertEqual(ingame_fav.record(self.up)["logged"], 0)
        self.snap(0.88, at="2026-12-15T01:29:00+00:00")
        self.up.http.get_json = lambda url, params=None, headers=None: (
            {"events": [dict(board()["events"][0], status={"type": {"state": "pre"}})]})
        self.assertEqual(ingame_fav.record(self.up)["logged"], 0)

    def test_graded_after_the_fee_and_shown_on_record(self):
        self.snap(0.89)
        ingame_fav.record(self.up)
        self.db.x("INSERT INTO settlements (ticker, result) VALUES (?,?)", (WIN, "yes"))
        self.db.commit()
        kalshi = SimpleNamespace(event_markets=lambda ev: [], market=lambda t: None)
        settle_pending(self.db, kalshi, datetime(2026, 12, 16, 12, tzinfo=timezone.utc), {"picks": {"fee_rate": 0.07}})
        st = ingame_fav.stats(self.db)
        self.assertEqual((st["n"], st["won"]), (1, 1))
        self.assertAlmostEqual(st["pnl"], 0.11 - 0.01, places=2)   # 11c win, 1c fee at 89c
        html = render_ingame_fav_practice({"ingame_fav": st}, {})
        self.assertIn("won 1 of 1 at 1 share", html)
        self.assertIn("It doesn't change Bet now", html)
        self.assertIn("Nothing saved yet", render_ingame_fav_practice({"ingame_fav": {}}, {}))


class Reflect(unittest.TestCase):
    def test_moves_in_words(self):
        a = {"n": 106, "avg_cents": 1.8}
        b = {"n": 99, "avg_cents": 0.7}
        # Dec 20 (her yes): plain counts, and the average's move said as a move, not as money earned.
        self.assertEqual(_picks_move(a, b), "7 more picks from last night's games: 106 now, past the 100 it needs.")
        self.assertEqual(_picks_move({"n": 96}, {"n": 95}), "1 more pick from last night's games: 96 now, needs 100.")
        self.assertEqual(_cents_move(a, b), "Average after fees up 1.1¢ a share from last night's games: now +1.8¢ a share.")
        self.assertEqual(_cents_move({"n": 5, "avg_cents": -0.3}, {"n": 4, "avg_cents": 0.2}),
                         "Average after fees down 0.5¢ a share from last night's games: now −0.3¢ a share.")
        self.assertEqual(_cents_move(a, None), "First finished picks from last night's games: now +1.8¢ a share.")

    def test_game_day_from_ticker(self):
        self.assertEqual(_game_day({"ticker": WIN, "day": "2026-12-15"}), "2026-12-14")
        self.assertEqual(_game_day({"ticker": "KXSEASON-26DEC31-X", "day": "2026-12-15"}), "2026-12-15")

    def test_flags_a_kind_whose_label_changed(self):
        before = {"name": "NBA No props shown 12+ hours before tip-off", "n": 99, "won": 80, "pnl": 0.5,
                  "avg_cents": 0.7, "days": 21, "need_days": 21, "label": "Still collecting"}
        after = dict(before, n=106, avg_cents=1.8, pnl=1.9, label="Can come back")
        g = {"run": {"started_at": "2026-12-17T11:40:00+00:00"},
             "practice_sum": {"last_day": "2026-12-16", "groups": {before["name"]: after}},
             "reflect_before": {"day": "2026-12-16", "kinds": {}, "groups": {before["name"]: before}},
             "kind_health": {}, "picks": [], "likely": [], "bets": {"rows": []}}
        html = render_reflect(g, {"picks": {}}, date(2026, 12, 17))
        self.assertIn("What last night's games changed for your kinds", html)
        self.assertIn("Kinds on Bet now and practice-only kinds. Every kind's full row is on", html)
        self.assertIn("NBA No props shown 12+ hours before tip-off · Practice only", html)
        self.assertIn("Was Still collecting, now Can come back.", html)
        import html as _h
        self.assertIn("7 more picks from last night's games: 106 now, past the 100 it needs.", _h.unescape(html))
        self.assertIn("class='pbar'", html)      # bars on the flag
        self.assertNotIn("Ideas being tested</div>", html)   # tests stay on Record


class TestCardFold(unittest.TestCase):
    def test_results_first_method_last_no_nested_fold(self):
        card = ("<div class='lbl'>Polymarket second opinion</div><div class='card'><p class='plain'>How it works."
                "</p><div class='nums'>results</div></div>")
        html = _fold_practice(card, "808 finished", "Dec 25")
        self.assertLess(html.index("results"), html.index("How it's measured"))
        self.assertEqual(html.count("<details"), 1)


if __name__ == "__main__":
    unittest.main()
