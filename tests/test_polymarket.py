"""Polymarket second opinion on NBA prop picks, practice only (Dec 11)."""
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from kweather import polymarket as pm
from kweather.digest import _POLY, _poly_line, _practice_headline, render_polymarket_practice
from kweather.storage import DB

CFG = {"props": {"polymarket": {"enabled": True, "since": "2026-12-11", "until": "2026-12-25",
                                "max_spread_cents": 10}}}


class FakeHttp:
    def __init__(self, events):
        self.events, self.params = events, None

    def get_json(self, url, params=None, headers=None):
        self.params = params
        return self.events


def _event(day, *markets):
    return {"slug": f"nba-sas-bos-{day}", "markets": list(markets)}


def _market(q, stat, line, bid, ask):
    return {"question": q, "sportsMarketType": stat, "line": line, "bestBid": bid, "bestAsk": ask}


class Polymarket(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def _pick(self, ticker, side, label, price, created="2026-12-11T15:00:00+00:00", result=None, pnl=None):
        self.db.x("INSERT INTO picks (category, ticker, side, label, price, created_at, result, pnl_dollars) "
                  "VALUES ('props',?,?,?,?,?,?,?)", (ticker, side, label, price, created, result, pnl))

    def test_reads_a_prop_and_skips_other_markets(self):
        r = pm.parse_market(_market("Payton Pritchard: Points O/U 14.5", "points", "14.5", "0.55", "0.58"),
                            "nba-sas-bos-2026-12-11")
        self.assertEqual((r["player"], r["stat"], r["line"], r["game_day"], r["bid"]),
                         ("payton pritchard", "points", 14.5, "2026-12-11", 0.55))
        self.assertIsNone(pm.parse_market({"question": "Celtics vs. Spurs", "sportsMarketType": "moneyline"}))

    def test_pick_matches_polymarket_line_half_a_point_below(self):
        key = pm.pick_key("KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15",
                          "Payton Pritchard (Boston) 15+ points, San Antonio at Boston, Fri 7:30 PM ET")
        self.assertEqual(key, ("payton pritchard", "points", 14.5, "2026-12-11"))
        # Kalshi's second copy of the same market counts too.
        self.assertEqual(pm.pick_key("KXNBA3PTPROT-26DEC11SASBOS-BOSPPRITCHARD11-3",
                                     "Payton Pritchard (Boston) 3+ threes, San Antonio at Boston")[1:3],
                         ("threes", 2.5))
        self.assertIsNone(pm.pick_key("KXNFLGAME-26DEC14NEBUF-BUF", "Buffalo wins"))

    def test_price_needs_a_real_market_and_flips_for_no(self):
        row = {"bid": 0.55, "ask": 0.59}
        self.assertAlmostEqual(pm.price_for(row, "yes", 0.10), 0.57)
        self.assertAlmostEqual(pm.price_for(row, "no", 0.10), 0.43)
        self.assertIsNone(pm.price_for({"bid": 0.30, "ask": 0.60}, "yes", 0.10))   # too wide
        self.assertIsNone(pm.price_for({"bid": None, "ask": 0.60}, "yes", 0.10))   # nobody buying

    def test_run_notes_each_pick_once_and_page_groups_results(self):
        self._pick("KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "yes",
                   "Payton Pritchard (Boston) 15+ points, San Antonio at Boston", 0.50)
        self._pick("KXNBAREB-26DEC11SASBOS-SASVWEMBANYAMA1-12", "no",
                   "Victor Wembanyama (San Antonio) 12+ rebounds, San Antonio at Boston", 0.40)
        self._pick("KXNBAAST-26DEC11SASBOS-BOSJBROWN7-6", "yes",
                   "Jaylen Brown (Boston) 6+ assists, San Antonio at Boston", 0.45)
        self._pick("KXNBAPTS-26DEC10LALBOS-BOSJTATUM0-30", "yes",   # before the test began
                   "Jayson Tatum (Boston) 30+ points", 0.50, created="2026-12-10T15:00:00+00:00")
        self.db.commit()
        http = FakeHttp([_event("2026-12-11",
                                _market("Payton Pritchard: Points O/U 14.5", "points", 14.5, 0.55, 0.59),
                                _market("Victor Wembanyama: Rebounds O/U 11.5", "rebounds", 11.5, 0.70, 0.74),
                                _market("Jaylen Brown: Assists O/U 5.5", "assists", 5.5, None, 0.5))])
        now = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)
        up = SimpleNamespace(cfg=CFG, http=http, db=self.db, now=now, now_iso=now.isoformat(timespec="seconds"))
        self.assertEqual(pm.run(up), {"markets": 3, "checked": 3, "near_tipoff": 0})
        self.assertEqual(http.params["series_id"], "10345")
        self.assertEqual(pm.run(up)["checked"], 0)   # noted once, at the first price
        got = pm.page_prices(self.db)
        self.assertEqual(got[("KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "yes")][1], "higher")
        self.assertEqual(got[("KXNBAREB-26DEC11SASBOS-SASVWEMBANYAMA1-12", "no")][1], "lower")  # 28c vs 40c
        self.assertEqual(got[("KXNBAAST-26DEC11SASBOS-BOSJBROWN7-6", "yes")], (None, "thin", False))

        self.db.x("UPDATE picks SET result='won', pnl_dollars=4.66 WHERE ticker LIKE 'KXNBAPTS-26DEC11%'")
        self.db.x("UPDATE picks SET result='lost', pnl_dollars=-4.17 WHERE ticker LIKE 'KXNBAREB%'")
        self.db.commit()
        st = pm.stats(self.db, CFG)
        self.assertEqual((st["higher"]["n"], st["higher"]["won"], st["higher"]["pnl"]), (1, 1, 4.66))
        self.assertEqual((st["lower"]["n"], st["lower"]["pnl"]), (1, -4.17))
        self.assertEqual(st["thin"]["open"], 1)
        self.assertEqual(st["none"]["n"] + st["none"]["open"], 0)   # Tatum's pick was before Dec 11

        g = {"poly": st}
        html = render_polymarket_practice(g, CFG)
        self.assertIn("Polymarket higher than Kalshi", html)
        self.assertIn("Won 1 of 1", html)
        self.assertIn("Dec 11 to Dec 25", html)   # from its settings (config.yaml runs to Jan 8 since Dec 25)
        self.assertIn("goes by the check close to tip-off", html)
        # Judged on the check close to tip-off (here the same picks stand in for it).
        self.assertEqual(_practice_headline("polymarket", dict(g, poly=dict(st, _late=st))),
                         "2 checked close to tip-off · Polymarket higher +$4.66, the rest −$4.17")

        _POLY.clear()
        _POLY.update(got)
        line = _poly_line({"ticker": "KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "side": "yes"})
        self.assertIn("Polymarket: 57¢ for the same line, higher than Kalshi's price for this pick, when the app", line)
        self.assertIn("barely traded when the app first showed it", _poly_line({"ticker": "KXNBAAST-26DEC11SASBOS-BOSJBROWN7-6", "side": "yes"}))
        self.assertEqual(_poly_line({"ticker": "OTHER", "side": "yes"}), "")
        _POLY.clear()

    def test_checks_again_close_to_tipoff_and_keeps_the_last(self):
        self._pick("KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "yes",
                   "Payton Pritchard (Boston) 15+ points, San Antonio at Boston", 0.50)
        self.db.commit()
        thin = _event("2026-12-11", _market("Payton Pritchard: Points O/U 14.5", "points", 14.5, None, 0.59))
        thin["endDate"] = "2026-12-12T00:30:00Z"   # 7:30 PM ET tip-off

        def run_at(hour, minute, event):
            now = datetime(2026, 12, 11, hour, minute, tzinfo=timezone.utc)
            return pm.run(SimpleNamespace(cfg=CFG, http=FakeHttp([event]), db=self.db, now=now,
                                          now_iso=now.isoformat(timespec="seconds")))
        self.assertEqual(run_at(15, 0, thin)["near_tipoff"], 0)     # 9.5 hours out: first check only
        self.assertEqual(run_at(22, 45, thin)["near_tipoff"], 1)    # 105 minutes out: thin then too
        busy = _event("2026-12-11", _market("Payton Pritchard: Points O/U 14.5", "points", 14.5, 0.60, 0.62))
        busy["endDate"] = thin["endDate"]
        self.assertEqual(run_at(23, 50, busy)["near_tipoff"], 1)    # 40 minutes out: now trading
        got = pm.page_prices(self.db)[("KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "yes")]
        self.assertAlmostEqual(got[0], 0.61)
        self.assertEqual(got[1:], ("higher", True))

        self.db.x("UPDATE picks SET result='won', pnl_dollars=4.66")
        self.db.commit()
        first, late = pm.stats(self.db, CFG), pm.stats(self.db, CFG, late=True)
        self.assertEqual((first["thin"]["n"], late["higher"]["n"]), (1, 1))
        html = render_polymarket_practice({"poly": dict(first, _late=late)}, CFG)
        self.assertIn("Checked again close to tip-off", html)
        _POLY.clear()
        _POLY.update(pm.page_prices(self.db))
        self.assertIn("61¢ for the same line, higher than Kalshi's price for this pick, close to tip-off",
                      _poly_line({"ticker": "KXNBAPTS-26DEC11SASBOS-BOSPPRITCHARD11-15", "side": "yes"}))
        _POLY.clear()

    def test_adds_new_columns_to_an_old_table(self):
        self.db.x("""CREATE TABLE poly_check (ticker TEXT, side TEXT, checked_at TEXT, kalshi_price REAL,
                     poly_bid REAL, poly_ask REAL, poly_price REAL, verdict TEXT, PRIMARY KEY (ticker, side))""")
        self.db.x("INSERT INTO poly_check VALUES ('T','yes','x',0.5,NULL,0.6,NULL,'thin')")
        self.assertEqual(pm.page_prices(self.db)[("T", "yes")], (None, "thin", False))

    def test_off_after_the_last_day(self):
        now = datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc)
        up = SimpleNamespace(cfg=CFG, http=FakeHttp([]), db=self.db, now=now, now_iso=now.isoformat())
        self.assertEqual(pm.run(up), {})
        self.assertEqual(render_polymarket_practice({}, {}), "")


if __name__ == "__main__":
    unittest.main()
