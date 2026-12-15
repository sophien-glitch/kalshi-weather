"""Practice-only weather sources (Dec 14, on her yes): NWS forecast range and Polymarket next to Kalshi."""
import sqlite3
import unittest
from datetime import date

from kweather import wx_practice as wx

BLOCK = """ KNYC    NBM  NBP GUIDANCE    12/15/2026  0100 UTC
     UTC    00  12| 00  12| 00  12
     FHR    23  35| 47  59| 71  83
     TXNMN  63  46| 47  37| 44  37
     TXNSD   2   2|  3   2|  1   1
     TXNP1  61  43| 43  34| 42  35
     TXNP2  62  44| 45  35| 43  36
     TXNP5  63  46| 46  37| 44  37
     TXNP7  64  47| 49  38| 45  37
     TXNP9  65  48| 51  39| 45  39""".splitlines()


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row

    def x(self, sql, args=()):
        self.c.execute(sql, args)

    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchall()


CFG = {"picks": {"fee_rate": 0.07, "weather_sources_practice": {
    "enabled": True, "min_edge_cents": 5, "extra_cities": [{"name": "Phoenix", "series": "KXHIGHTPHX"}]}}}


class NbpBulletin(unittest.TestCase):
    def test_high_for_the_day_is_the_column_valid_at_00z_next_day(self):
        nb = wx.parse_nbp_block(BLOCK, date(2026, 12, 15))
        self.assertEqual((nb["mean"], nb["sd"], nb["p10"], nb["p90"]), (63, 2, 61, 65))
        nb2 = wx.parse_nbp_block(BLOCK, date(2026, 12, 16))
        self.assertEqual(nb2["mean"], 47)

    def test_day_past_the_bulletin_is_none(self):
        self.assertIsNone(wx.parse_nbp_block(BLOCK, date(2026, 12, 25)))
        self.assertIsNone(wx.parse_nbp_block([], date(2026, 12, 15)))


class Chances(unittest.TestCase):
    def test_brackets_add_up_to_one(self):
        parts = [wx.normal_chance(63, 2, None, 60), wx.normal_chance(63, 2, 61, 62),
                 wx.normal_chance(63, 2, 63, 64), wx.normal_chance(63, 2, 65, None)]
        self.assertAlmostEqual(sum(parts), 1.0, places=6)
        self.assertGreater(parts[2], parts[1])

    def test_polymarket_titles(self):
        self.assertEqual(wx.poly_range("62-63°F"), (62, 63))
        self.assertEqual(wx.poly_range("61°F or below"), (None, 61))
        self.assertEqual(wx.poly_range("72°F or higher"), (72, None))
        self.assertEqual(wx.poly_slug("nyc", date(2026, 12, 15)), "highest-temperature-in-nyc-on-december-15-2026")

    def test_pick_needs_the_edge_after_the_fee(self):
        self.assertEqual(wx.pick_of(0.70, 0.60, 0.42, 0.05), ("yes", 0.60))
        self.assertIsNone(wx.pick_of(0.63, 0.60, 0.42, 0.05))
        self.assertEqual(wx.pick_of(0.20, 0.40, 0.62, 0.05), ("no", 0.62))


class Stats(unittest.TestCase):
    def test_groups_by_source_hour_and_kalshi_favorite(self):
        db = DB()
        wx.setup(db)
        rows = [("nbm", 8, "New York", "2026-12-15", "A", 61, 62, 0.70, 0.55, 0.47, "yes"),
                ("nbm", 8, "New York", "2026-12-15", "B", 63, 64, 0.20, 0.30, 0.72, "no"),
                ("polymarket", 8, "New York", "2026-12-15", "A", 61, 62, 0.56, 0.55, 0.47, "yes"),
                ("nbm", 12, "Phoenix", "2026-12-15", "C", 70, 71, 0.10, 0.40, 0.62, "yes"),
                ("nbm", 8, "New York", "2026-12-16", "D", 61, 62, 0.90, 0.50, 0.52, None)]
        for r in rows:
            db.x("INSERT INTO wx_practice VALUES (?,?,?,?,?,?,?,?,?,?,'t',?)", r)
        d = wx.stats(db, CFG)
        g = d["groups"]
        self.assertEqual(g[("NWS forecast range", 8)]["n"], 2)       # A yes (won), B no (won)
        self.assertEqual(g[("NWS forecast range", 8)]["won"], 2)
        self.assertNotIn(("Polymarket price", 8), g)                 # 1c edge isn't enough
        self.assertEqual(g[("NWS range, Phoenix and Dallas", 12)]["won"], 0)
        self.assertEqual(g[("Kalshi favorite, your 5 cities", 8)]["n"], 1)
        self.assertEqual(g[("Kalshi favorite, your 5 cities", 8)]["won"], 1)
        self.assertEqual(d["waiting"], 1)
        self.assertEqual(d["days"], 1)

    def test_off_means_nothing(self):
        self.assertEqual(wx.stats(DB(), {"picks": {}}), {})




class Station(unittest.TestCase):
    def test_station_from_kalshi_rules(self):
        class K:
            def open_markets(self, s):
                return [{"rules_primary": "If the maximum temperature recorded at Dallas (CLIDFW) for Dec 15, 2026, is greater than 61"}]

        class Up:
            pass
        up = Up()
        up.db, up.kalshi, up.now_iso = DB(), K(), "t"
        wx.setup(up.db)
        self.assertEqual(wx.series_station(up, "KXHIGHTDAL"), "KDFW")
        up.kalshi = None   # saved, so no second lookup
        self.assertEqual(wx.series_station(up, "KXHIGHTDAL"), "KDFW")


if __name__ == "__main__":
    unittest.main()
