import unittest
from datetime import date, datetime, timedelta, timezone

from kweather import weather_edges as we
from kweather.longshot import grade_longshots, log_longshots, summary
from kweather.config import load_config
from kweather.storage import DB

NY = {"name": "New York", "series": "KXHIGHNY", "station": "KNYC", "station_name": "Central Park",
      "rules_code": "CLINYC", "utc_offset_standard": -5}
NWS_RULES = ("If the highest temperature recorded in Central Park, New York for November 27, 2026 as "
             "reported by the National Weather Service's Climatological Report (Daily), is between 54-55°, "
             "then the market resolves to Yes.")
TWC_RULES = NWS_RULES.replace("the National Weather Service's Climatological Report (Daily)",
                              "The Weather Company")


class OfficialHigh(unittest.TestCase):
    def test_six_hour_max_from_remarks(self):
        raw = "KNYC 261551Z 27008KT 10SM FEW250 16/01 A3012 RMK AO2 SLP199 T01560010 10167 20089 58012"
        self.assertAlmostEqual(we.six_hour_max_f(raw), 16.7 * 9 / 5 + 32)
        self.assertAlmostEqual(we.six_hour_max_f("KDEN 1Z RMK AO2 11012 21056"), -1.2 * 9 / 5 + 32)
        self.assertIsNone(we.six_hour_max_f("KNYC 261451Z 16/01 A3012 RMK AO2 SLP199 T01560010"))
        self.assertIsNone(we.six_hour_max_f("KNYC 10167 no remarks here"))
        self.assertIsNone(we.six_hour_max_f(None))

    def test_official_usually_a_degree_above_hourly(self):
        p = we.official_pmf(60.4)
        self.assertAlmostEqual(sum(p.values()), 1)
        self.assertAlmostEqual(p[61], 0.51)
        self.assertAlmostEqual(p[60], 0.39)

    def test_never_below_six_hour_max(self):
        p = we.official_pmf(60.4, 61.2)
        self.assertNotIn(59, p)
        self.assertNotIn(60, p)
        self.assertAlmostEqual(p[61], 0.91)

    def test_combine_takes_the_warmer(self):
        p = we.combine_max({60: 1.0}, {58: 0.5, 62: 0.5})
        self.assertAlmostEqual(p[60], 0.5)
        self.assertAlmostEqual(p[62], 0.5)
        self.assertNotIn(58, p)


class CityBias(unittest.TestCase):
    def test_learned_bias_needs_days_and_is_shrunk(self):
        self.assertEqual(we.learned_bias([("d", 2.0)] * 6), 0.0)
        self.assertAlmostEqual(we.learned_bias([("d", 2.0)] * 10), 2.0 * 10 / 15)
        self.assertEqual(we.learned_bias([("d", 9.0)] * 30), 4.0)

    def test_misses_use_the_evening_before(self):
        db = DB(":memory:")
        db.x("INSERT INTO market_snapshots (category, city, ticker, market_date) VALUES ('weather','New York','T1','2026-11-20')")
        db.x("INSERT INTO settlements VALUES ('T1','E','no','58','x')")
        # Evening before at 5 PM local (22:00 UTC): forecast 55. Later that night: 60 (too late).
        db.x("INSERT INTO weather_blend (evaluated_at, city, ticker, market_date, anchor_f) VALUES "
             "('2026-11-19T22:00:00+00:00','New York','T1','2026-11-20',55)")
        db.x("INSERT INTO weather_blend (evaluated_at, city, ticker, market_date, anchor_f) VALUES "
             "('2026-11-20T02:00:00+00:00','New York','T1','2026-11-20',60)")
        now = datetime(2026, 11, 22, 15, tzinfo=timezone.utc)
        self.assertEqual(we.forecast_misses(db, "New York", -5, now), [("2026-11-20", 3.0)])


class RulesCheck(unittest.TestCase):
    def test_quiet_when_rules_are_nws_and_name_the_station(self):
        db = DB(":memory:")
        we.setup(db)
        warn, status = we.check_rules(db, NY, [{"rules_primary": NWS_RULES}], "2026-11-26T12:00:00+00:00")
        self.assertEqual(warn, [])
        self.assertEqual(status["source"], "NWS climate report")
        self.assertTrue(status["station_named"])

    def test_warns_on_weather_company_and_on_a_change(self):
        db = DB(":memory:")
        we.setup(db)
        we.check_rules(db, NY, [{"rules_primary": NWS_RULES}], "2026-11-20T12:00:00+00:00")
        warn, status = we.check_rules(db, NY, [{"rules_primary": TWC_RULES}], "2026-11-26T12:00:00+00:00")
        self.assertTrue(status["changed"])
        self.assertTrue(any("The Weather Company, not the NWS" in w for w in warn))
        self.assertTrue(any("changed this market's rules from the NWS climate report" in w for w in warn))
        # A week later the change is no longer news, but the source warning stays.
        warn, status = we.check_rules(db, NY, [{"rules_primary": TWC_RULES}], "2026-12-04T12:00:00+00:00")
        self.assertFalse(status["changed"])
        self.assertEqual(len(warn), 1)


class Ceiling(unittest.TestCase):
    def test_table_and_pmf(self):
        db = DB(":memory:")
        # 20 past days: best reading by 2 PM local is 50, the official high ends up 52.
        for i in range(20):
            d = date(2026, 11, 1) + timedelta(days=i)
            db.x("INSERT INTO market_snapshots (category, city, ticker, market_date) VALUES (?,?,?,?)",
                 ("weather", "New York", f"T{i}", d.isoformat()))
            db.x("INSERT INTO settlements VALUES (?,?,?,?,?)", (f"T{i}", "E", "no", "52", "x"))
            for h in range(0, 14):
                t = datetime(d.year, d.month, d.day, h, tzinfo=timezone(timedelta(hours=-5)))
                db.x("INSERT INTO observations VALUES (1,'x','New York','KNYC',?,?)",
                     (t.astimezone(timezone.utc).isoformat(), 40 + h * 10 / 13))
        now = datetime(2026, 11, 26, 19, tzinfo=timezone.utc)
        table = we.ceiling_table(db, NY, -5, now)
        self.assertEqual(table["_n"][14], 20)
        p, n = we.ceiling_pmf(table, 14, 55.2)
        self.assertEqual(n, 20)
        self.assertEqual(p, {57: 1.0})
        self.assertEqual(we.ceiling_pmf(table, 14, 55.2, min_days=30), ({}, 20))


class FakeUp:
    def __init__(self, db, now):
        self.db, self.now = db, now
        self.now_iso = now.isoformat(timespec="seconds")
        self.cfg = load_config()


class LongShotNo(unittest.TestCase):
    def mk(self, ticker, d, yb, na):
        return {"ticker": ticker, "market_date": d, "label": ticker, "yes_bid": yb, "no_ask": na}

    def test_logs_only_cheap_ranges_for_tomorrow_late_afternoon(self):
        db = DB(":memory:")
        today = date(2026, 11, 26)
        ms = [self.mk("A", today + timedelta(days=1), 0.02, 0.97),
              self.mk("B", today + timedelta(days=1), 0.10, 0.89),   # too pricey
              self.mk("C", today, 0.02, 0.97)]                       # today, not tomorrow
        noon = FakeUp(db, datetime(2026, 11, 26, 17, tzinfo=timezone.utc))   # noon in New York
        self.assertEqual(log_longshots(noon, NY, ms, today), 0)
        five = FakeUp(db, datetime(2026, 11, 26, 22, tzinfo=timezone.utc))   # 5 PM in New York
        self.assertEqual(log_longshots(five, NY, ms, today), 1)
        self.assertEqual(log_longshots(five, NY, ms, today), 0)              # once per range
        db.x("INSERT INTO settlements VALUES ('A','E','no','50','x')")
        self.assertEqual(grade_longshots(db, five.cfg, five.now_iso), 1)
        s = summary(db)
        self.assertEqual((s["logged"], s["done"], s["won"]), (1, 1, 1))
        self.assertGreater(s["pnl"], 0)


class OnSampleData(unittest.TestCase):
    def test_update_saves_six_hour_max_and_rules_and_page_shows_checks(self):
        import os
        import tempfile
        from kweather.demo import FakeHttp
        from kweather.digest import write_digest
        from kweather.pipeline import Updater
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 19, 0, tzinfo=timezone.utc)   # 2 PM in New York
            up = Updater(cfg, FakeHttp(now, cities), db, now_utc=now)
            up.run()
            self.assertEqual(up.problems, [])
            self.assertGreater(db.q("SELECT COUNT(*) n FROM obs_max6")[0]["n"], 0)
            self.assertIsNotNone(up.obs_max6(cities[0], date(2026, 11, 20)))
            self.assertEqual(up.weather_notes["rules"][0]["source"], "NWS climate report")
            path, _ = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            self.assertIn("Weather checks", page)
            self.assertIn("Long-shot No test", page)


class V4StationAndWidth(unittest.TestCase):
    def test_learned_spread_needs_days_shrinks_and_has_a_floor(self):
        self.assertIsNone(we.learned_spread([("d", 1.0)] * 2))
        # Misses of +1 and -1 (spread 1.0) with 4 days, pulled toward 2.0 as if 5 more days.
        sd = we.learned_spread([("a", 1.0), ("b", -1.0)] * 2)
        self.assertAlmostEqual(sd, ((4 * 1.0 + 5 * 4.0) / 9) ** 0.5)
        self.assertEqual(we.learned_spread([("d", 0.0)] * 40), 1.2)
        self.assertEqual(we.learned_spread([("a", 9.0), ("b", -9.0)] * 20), 4.0)

    def test_five_minute_station_starts_from_its_own_default(self):
        offs, kind = we.station_offsets({}, 100)
        self.assertEqual(kind, "5-minute")
        self.assertAlmostEqual(offs[0], 0.5)
        self.assertAlmostEqual(offs[-1], 0.25)
        offs, kind = we.station_offsets({}, 20)
        self.assertEqual(kind, "hourly")
        self.assertAlmostEqual(offs[1], 0.51)

    def test_station_learns_from_its_days(self):
        # Ten days where the official high came in 1F under the best reading.
        offs, _ = we.station_offsets({-1: 10}, 100, shrink_days=10)
        self.assertAlmostEqual(offs[-1], (10 + 10 * 0.25) / 20)
        self.assertAlmostEqual(sum(offs.values()), 1)

    def test_reading_gaps_counts_each_settled_day(self):
        db = DB(":memory:")
        db.x("INSERT INTO market_snapshots (category, city, ticker, market_date) VALUES ('weather','New York','T1','2026-11-20')")
        db.x("INSERT INTO settlements VALUES ('T1','E','no','58','x')")
        for i in range(60):   # 5-minute readings from 10 AM local, best 58.6
            t = datetime(2026, 11, 20, 15, tzinfo=timezone.utc) + timedelta(minutes=5 * i)
            db.x("INSERT INTO observations (city, station, obs_time, temp_f) VALUES (?,?,?,?)",
                 ("New York", "KNYC", t.isoformat(), 58.6 if i == 30 else 55.0))
        gaps, per = we.reading_gaps(db, NY, -5, datetime(2026, 11, 22, tzinfo=timezone.utc))
        self.assertEqual(gaps, {-1: 1})
        self.assertEqual(per, 60)
        offs, kind = we.station_offsets(gaps, per)
        self.assertEqual(kind, "5-minute")
        self.assertGreater(offs[-1], 0.25)

    def test_weather_has_a_20c_floor_and_v4_notes_show(self):
        import os
        import tempfile
        from kweather.demo import FakeHttp
        from kweather.pipeline import Updater
        cfg = load_config()
        self.assertEqual(cfg["picks"]["weather_min_price_cents"], 20)
        cities = [dict(c, enabled=c["name"] == "New York") for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 19, 0, tzinfo=timezone.utc)
            up = Updater(cfg, FakeHttp(now, cities), db, now_utc=now)
            up.run()
            self.assertEqual(up.problems, [])
            self.assertIn("New York", up.weather_notes["offsets"])
            self.assertIn("New York", up.weather_notes["spread"])
            low = db.q("""SELECT COUNT(*) n FROM evaluations WHERE category='weather' AND flagged=1
                          AND price < 0.20""")[0]["n"]
            self.assertEqual(low, 0)


if __name__ == "__main__":
    unittest.main()
