"""Likely winners (near-sure, no edge) and build-your-own combos."""
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from kweather.builds import build_combos, build_safer, likely_winners, max_price, sure_things
from kweather.config import load_config
from kweather.digest import render_builds, render_likely_winners
from kweather.fees import fee_per_contract
from kweather.storage import DB

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
DAY = "2026-11-26"
TODAY = date(2026, 11, 26)


def ev(db, ticker, side="no", prob=0.9, price=0.86, ev_c=-0.5, cat="props", flagged=0, skip="expected gain 0.4¢ is under 10.0¢",
       date=DAY):
    db.x("INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker, market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged, skip_reason, model_version, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (1, NOW.isoformat(), cat, "NFL", ticker, ticker.rsplit("-", 1)[0], date,
          "Will Shipley (Philadelphia) 20+ receiving yards, Philadelphia at Dallas, Thu 4:30 PM ET",
          side, prob, price, 0.01, ev_c, 100, flagged, skip, "v", None))


def leg(ticker, prob, price, day=DAY):
    return {"ticker": ticker, "side": "no", "prob": prob, "price": price, "fee": 0.01, "label": ticker,
            "category": "props", "city": "NFL", "market_date": day}


class LikelyWinners(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.d.name, "t.db"))
        self.cfg = load_config()

    def tearDown(self):
        self.d.cleanup()

    def test_near_sure_no_edge_listed_one_per_player_line(self):
        ev(self.db, "KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25", prob=0.93, price=0.90)
        ev(self.db, "KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-30", prob=0.95, price=0.93)  # same line: pricier
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETSVAKI33-30", prob=0.88, price=0.89)     # Kalshi above app
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETJGIBBS26-80", prob=0.80, price=0.75)    # under 85%
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETAST14-50", prob=0.9, price=0.8, flagged=1)  # already a pick
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETAST14-60", prob=0.9, price=0.8, skip="player out")
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-CHIMOORE2-40", side="yes", prob=0.9, price=0.85)  # Yes hidden
        got = likely_winners(self.db, 1, self.cfg, {"props-yes", "weather"})
        self.assertEqual([r["ticker"] for r in got], ["KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25"])

    def test_render_shows_risk_and_what_a_loss_costs(self):
        ev(self.db, "KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25", prob=0.93, price=0.90)
        rows = likely_winners(self.db, 1, self.cfg, set())
        html = render_likely_winners(rows, self.cfg)
        self.assertIn("Likely winners, no edge", html)
        self.assertIn("Risk 91¢ to win 9¢", html)
        self.assertIn("One loss costs about 10 wins", html)
        self.assertIn("data-live='lw'", html)

    def test_sure_things_allow_kalshi_a_bit_above_the_app(self):
        ev(self.db, "KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25", prob=0.90, price=0.93)  # Kalshi above: still in
        ev(self.db, "KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-30", prob=0.93, price=0.95)  # same line, pricier
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETSVAKI33-30", prob=0.88, price=0.70)     # Kalshi under 80¢
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETJGIBBS26-80", prob=0.80, price=0.85)    # app under 85%
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETAST14-50", prob=0.9, price=0.98)        # costs too much
        ev(self.db, "KXNFLRECYDS-26NOV26CHIDET-DETAST14-60", prob=0.9, price=0.85, flagged=1)  # already a pick
        got = sure_things(self.db, 1, self.cfg, {"props-yes"})
        self.assertEqual([r["ticker"] for r in got], ["KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25"])


class Builds(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_max_price_clears_the_bar_after_the_fee(self):
        p = max_price(0.80, 8)
        self.assertGreaterEqual((0.80 - p - fee_per_contract(p, 10)) * 100, 8)
        q = p + 0.01
        self.assertLess((0.80 - q - fee_per_contract(q, 10)) * 100, 8)
        self.assertIsNone(max_price(0.08, 8))

    def test_builds_mix_games_and_flag_same_game(self):
        legs = [leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20", 0.94, 0.83),
                leg("KXNFLRSHYDS-26NOV26PHIDAL-DALKTURPIN9-15", 0.87, 0.76),
                leg("KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10", 0.83, 0.71),
                leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-25", 0.96, 0.90),  # same line as the first
                leg("KXNFLRECYDS-26NOV27DENPIT-PITPFREIERMUTH88-50", 0.92, 0.89, day="2026-11-27"),
                leg("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-90", 0.60, 0.40)]       # too unsure for a leg
        out = build_combos(legs, self.cfg, date.fromisoformat)
        today = out[TODAY]
        self.assertTrue(today)
        tickers = {l["ticker"] for c in today for l in c["legs"]}
        self.assertNotIn("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-90", tickers)
        self.assertEqual(sum("SHIPLEY28" in t for t in tickers), 1)
        first2 = [c for c in today if len(c["legs"]) == 2 and not c["same_game"]]
        self.assertTrue(first2)
        c = first2[0]
        self.assertAlmostEqual(c["chance"], 0.96 * 0.83, places=6)
        self.assertGreaterEqual((c["chance"] - c["max_price"] - fee_per_contract(c["max_price"], 10)) * 100, 8)
        # Two-leg combos come first: fewer legs, less of Kalshi's markup.
        self.assertTrue(all(len(c["legs"]) == 2 for c in today))
        # Each leg is used once, so the day's combos don't repeat the same legs.
        used = [l["ticker"] for c in today for l in c["legs"]]
        self.assertEqual(len(used), len(set(used)))
        # Allowing reuse brings back the same-game one, flagged.
        cfg = dict(self.cfg, combos=dict(self.cfg["combos"], build=dict(self.cfg["combos"]["build"], max_leg_uses=3)))
        self.assertTrue(any(c["same_game"] for c in build_combos(legs, cfg, date.fromisoformat)[TODAY]))
        # Friday's lone leg can't make a combo by itself.
        self.assertNotIn(date(2026, 11, 27), out)

    def test_edge_combos_skip_sure_things_and_need_the_bar_at_kalshi_prices(self):
        legs = [dict(leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20", 0.96, 0.95), kind="sure"),
                dict(leg("KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10", 0.95, 0.94), kind="sure"),
                dict(leg("KXNBAPTS-26NOV26LALBOS-LALLJAMES23-15", 0.90, 0.88), kind="pick"),
                dict(leg("KXNBAREB-26NOV26NYKMIA-NYKJBRUNSON11-2", 0.90, 0.88), kind="pick")]
        # The two picks make 81% at 77¢ on Kalshi: about 2¢ after the fee, under 8¢.
        self.assertEqual(build_combos(legs, self.cfg, date.fromisoformat), {})

    def test_three_legs_need_a_bigger_edge(self):
        legs = [leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20", 0.94, 0.83),
                leg("KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10", 0.92, 0.80),
                leg("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-50", 0.90, 0.80)]
        cfg = dict(self.cfg, combos=dict(self.cfg["combos"], build=dict(self.cfg["combos"]["build"], show=4, max_leg_uses=3)))
        three = [c for c in build_combos(legs, cfg, date.fromisoformat)[TODAY] if len(c["legs"]) == 3][0]
        p = three["max_price"]
        self.assertGreaterEqual((three["chance"] - p - fee_per_contract(p, 10)) * 100, 12)
        self.assertLess((three["chance"] - p - 0.01 - fee_per_contract(p + 0.01, 10)) * 100, 12)

    def test_safer_combos_mix_in_sure_things(self):
        legs = [dict(leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20", 0.94, 0.90), kind="sure"),
                dict(leg("KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10", 0.92, 0.89), kind="sure"),
                dict(leg("KXNBAPTS-26NOV26LALBOS-LALLJAMES23-15", 0.88, 0.80), kind="pick"),
                dict(leg("KXNBAREB-26NOV26NYKMIA-NYKJBRUNSON11-2", 0.86, 0.79), kind="pick"),
                dict(leg("KXNFLRSHYDS-26NOV26PHIDAL-DALKTURPIN9-15", 0.95, 0.92), kind="sure"),  # same game as Shipley
                dict(leg("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-50", 0.78, 0.70), kind="sure")]    # under 80%
        out = build_safer(legs, self.cfg, date.fromisoformat)[TODAY]
        self.assertTrue(out)
        used = [l["ticker"] for c in out for l in c["legs"]]
        self.assertEqual(len(used), len(set(used)))
        self.assertNotIn("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-50", used)
        for c in out:
            self.assertEqual(len({l["ticker"].split("-")[1] for l in c["legs"]}), len(c["legs"]))
            self.assertTrue(any(l["kind"] == "sure" for l in c["legs"]))
            self.assertGreaterEqual(c["chance"], 0.60)
            be = c["break_even"]
            self.assertGreaterEqual(c["chance"] - be - fee_per_contract(be, 10), 0)
            fee = fee_per_contract(c["kalshi"], 10)
            self.assertAlmostEqual(c["edge"], (c["chance"] - c["kalshi"] - fee) * 100, places=6)
        # A combo with no sure thing isn't a safer combo: it would only repeat the picks.
        picks = [l for l in legs if l["kind"] == "pick"]
        self.assertEqual(build_safer(picks, self.cfg, date.fromisoformat), {})

    def test_page_card(self):
        g = {"picks": [], "likely": [], "mine": {},
             "likely_winners": [dict(leg("KXNFLRECYDS-26NOV26KCBUF-KCTKELCE87-20", 0.95, 0.93)),
                                dict(leg("KXNBAPTS-26NOV26LALBOS-LALLJAMES23-15", 0.93, 0.92))],
             "sure_things": [],
             "picks_": [leg("KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20", 0.94, 0.83),
                                leg("KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10", 0.90, 0.80)]}
        g["picks"] = g.pop("picks_")
        html = render_builds(g, self.cfg, TODAY)
        self.assertIn("Build your own", html)
        self.assertIn("<b>2 legs", html)
        self.assertIn("Pay ≤ ", html)
        self.assertIn("class='lck'", html)
        self.assertIn("Pay up to", html)
        self.assertIn("data-legs='KXNFLRECYDS-26NOV26PHIDAL-PHIWSHIPLEY28-20,KXNFLRSHYDS-26NOV26CHIDET-DETSVAKI33-10'",
                      html)
        self.assertIn("Different games", html)
        self.assertIn("On average there", html)
        self.assertIn("sure thing", html)
        self.assertIn("<b>With an edge</b>: up to", html)   # Dec 14: limits as a short list
        self.assertIn("Safer, mixing in sure things", html)
        self.assertIn("Break-even", html)
        self.assertIn("up to 3 a day", html)
        empty = render_builds({"picks": [], "likely": [], "likely_winners": [], "sure_things": []}, self.cfg, TODAY)
        self.assertIn("No combo of the app's legs clears the bar", empty)


if __name__ == "__main__":
    unittest.main()
