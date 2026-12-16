"""Checks the parts that decide picks. Run with: python run.py test"""
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from kweather.config import load_config
from kweather.demo import FakeHttp
from kweather.digest import write_digest
from kweather.fees import fee_per_contract, taker_fee_total
from kweather.flag import evaluate
from kweather.model import (apply_floor, label_range, member_pmf, prob_in, strike_range,
                            yes_range)
from kweather.pipeline import Updater
from kweather.settle import pick_pnl
from kweather.sources import openmeteo
from kweather.sources.kalshi import depth_from_orderbook, event_date, parse_market
from kweather.storage import DB


class Fees(unittest.TestCase):
    def test_matches_fee_table(self):
        # 0.07 x 100 x 0.5 x 0.5 = $1.75 for 100 contracts at 50c
        self.assertAlmostEqual(taker_fee_total(0.50, 100), 1.75)
        self.assertAlmostEqual(fee_per_contract(0.30, 100), 0.0147)

    def test_rounds_up_small_orders(self):
        self.assertAlmostEqual(taker_fee_total(0.50, 1), 0.02)  # 1.75c rounds up to 2c


class KalshiParsing(unittest.TestCase):
    def test_event_date(self):
        self.assertEqual(event_date("KXHIGHNY-26NOV20"), date(2026, 11, 20))
        self.assertIsNone(event_date("KXHIGHNY"))

    def test_dollar_strings_and_legacy_cents(self):
        new = parse_market({"ticker": "A", "event_ticker": "KXHIGHNY-26NOV20",
                            "yes_ask_dollars": "0.3100", "yes_bid_size_fp": "120.00"})
        old = parse_market({"ticker": "A", "event_ticker": "KXHIGHNY-26NOV20", "yes_ask": 31,
                            "yes_bid_size": 120})
        self.assertAlmostEqual(new["yes_ask"], 0.31)
        self.assertAlmostEqual(old["yes_ask"], 0.31)
        self.assertEqual(new["yes_bid_size"], 120.0)

    def test_orderbook_depth(self):
        ob = {"orderbook_fp": {"yes_dollars": [["0.2900", "40.00"], ["0.3000", "15.00"]],
                               "no_dollars": [["0.6800", "25.00"], ["0.6900", "70.00"]]}}
        self.assertEqual(depth_from_orderbook(ob), (70.0, 15.0))


class Ranges(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(label_range("56° to 57°"), (56, 57))
        self.assertEqual(label_range("61° or above"), (61, None))
        self.assertEqual(label_range("52° or below"), (None, 52))
        self.assertEqual(label_range(">60°"), (61, None))
        self.assertEqual(label_range("<53°"), (None, 52))

    def test_strict_edges(self):
        self.assertEqual(strike_range("between", 56, 57), (56, 57))
        self.assertEqual(strike_range("greater", 60, None), (61, None))
        self.assertEqual(strike_range("less", None, 53), (None, 52))

    def test_label_wins_and_flags_disagreement(self):
        rng, note = yes_range({"ticker": "X", "label": "60° or above", "strike_type": "greater",
                               "floor": 60, "cap": None})
        self.assertEqual(rng, (60, None))
        self.assertIsNotNone(note)


class Model(unittest.TestCase):
    def test_probabilities_sum_to_one(self):
        pmf = member_pmf([55, 56, 57, 58], spread_f=1.5)
        self.assertAlmostEqual(sum(pmf.values()), 1.0, places=6)
        brackets = [(None, 53), (54, 55), (56, 57), (58, 59), (60, None)]
        self.assertAlmostEqual(sum(prob_in(pmf, b) for b in brackets), 1.0, places=6)

    def test_floor_from_readings(self):
        pmf = apply_floor(member_pmf([55, 56, 57], 1.5), 57)
        self.assertEqual(prob_in(pmf, (None, 56)), 0)
        self.assertAlmostEqual(sum(pmf.values()), 1.0)


class Forecasts(unittest.TestCase):
    def test_members_and_standard_time_day(self):
        tz = timezone(timedelta(hours=-5))
        start = datetime(2026, 11, 20, tzinfo=tz)
        times = [int((start + timedelta(hours=h)).timestamp()) for h in range(24)]
        raw = {"hourly": {"time": times, "temperature_2m": [50] * 23 + [60],
                          "temperature_2m_member01": [40 + h for h in range(24)]}}
        series = dict(openmeteo.member_series(raw))
        self.assertEqual(set(series), {"control", "member01"})
        self.assertEqual(openmeteo.daily_highs(series["member01"], -5), {date(2026, 11, 20): 63})


class Picks(unittest.TestCase):
    cfg = {"paper_stake": 10, "fee_rate": 0.07, "min_ev_cents": 5, "min_contracts_available": 20,
           "min_price_cents": 3, "max_price_cents": 97}
    ctx = {"city": "New York", "date_str": "Fri Nov 20", "members": 120, "fresh": True}
    mkt = {"label": "56° to 57°", "yes_ask": 0.30, "yes_bid": 0.28, "no_ask": 0.72,
           "yes_ask_size": 50, "no_ask_size": 50}

    def test_flags_yes_when_gap_beats_fees(self):
        yes, no = evaluate(self.mkt, 0.40, self.ctx, self.cfg)
        self.assertEqual(yes["flagged"], 1)
        self.assertAlmostEqual(yes["ev_cents"], 8.5, places=1)
        self.assertEqual(no["flagged"], 0)

    def test_skips_thin_markets(self):
        yes, _ = evaluate(dict(self.mkt, yes_ask_size=5), 0.40, self.ctx, self.cfg)
        self.assertEqual(yes["flagged"], 0)
        self.assertIn("shares available", yes["skip_reason"])

    def test_pnl(self):
        self.assertEqual(pick_pnl("yes", 0.30, 10, "yes")[1], 10 * 0.70 - 0.15)
        self.assertEqual(pick_pnl("no", 0.70, 10, "yes")[1], -10 * 0.70 - 0.15)


class EndToEnd(unittest.TestCase):
    def test_three_days_on_sample_data(self):
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] in ("New York", "Chicago")) for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
            for when in (now - timedelta(days=2), now - timedelta(days=1), now):
                fake = FakeHttp(when, cities)
                up = Updater(cfg, fake, db, now_utc=when)
                up.run()
                self.assertEqual(up.problems, [])
            # the demo rejects the first GFS name, so the fallback name must have been used
            used = {r["model_name"] for r in db.q("SELECT DISTINCT model_name FROM forecast_members")}
            self.assertIn("ncep_gefs025", used)
            graded = db.q("SELECT COUNT(*) n FROM picks WHERE result IS NOT NULL")[0]["n"]
            self.assertGreater(db.q("SELECT COUNT(*) n FROM settlements")[0]["n"], 0)
            self.assertGreaterEqual(graded, 1)
            path, g = write_digest(db, cfg, os.path.join(d, "p.html"))
            page = open(path).read()
            self.assertIn("id='picks'", page)
            self.assertIn("<title>Edge Piece</title>", page)
            self.assertIn("aria-label='Edge Piece'", page)
            self.assertIn("apple-touch-icon", page)
            self.assertIn("location.reload()", page)
            with open(os.path.join(d, "icon-180.png"), "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
            self.assertTrue(os.path.exists(os.path.join(d, "manifest.webmanifest")))
            for name in ("icon-32.png", "icon-192.png", "icon-512.png", "icon.svg"):
                self.assertTrue(os.path.exists(os.path.join(d, name)))
            # never touches anything but read-only GETs
            self.assertFalse(any("/portfolio" in c or "/orders" in c for c in fake.calls))


class RawCleanup(unittest.TestCase):
    def test_deletes_only_old_raw_replies(self):
        cfg = dict(load_config(), keep_raw_days=30)
        now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            for days_ago in (45, 31, 29, 1):
                when = (now - timedelta(days=days_ago)).isoformat(timespec="seconds")
                db.save_raw(1, when, "test", str(days_ago), {"x": days_ago})
            db.commit()
            up = Updater(cfg, FakeHttp(now, []), db, now_utc=now)
            up.prune_raw()
            left = sorted(int(r["key"]) for r in db.q("SELECT key FROM raw_responses"))
            self.assertEqual(left, [1, 29])
            self.assertEqual(up.counts["_pruned"], {"raw_replies": 2})

    def test_zero_keeps_everything(self):
        cfg = dict(load_config(), keep_raw_days=0)
        now = datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            db.save_raw(1, "2020-01-01T00:00:00+00:00", "test", "old", {})
            db.commit()
            Updater(cfg, FakeHttp(now, []), db, now_utc=now).prune_raw()
            self.assertEqual(db.q("SELECT COUNT(*) n FROM raw_responses")[0]["n"], 1)


if __name__ == "__main__":
    unittest.main()


class AnchoredBlend(unittest.TestCase):
    def test_members_slide_to_the_anchor(self):
        from kweather.model import anchored_pmf
        pmf = anchored_pmf([60, 61, 62], anchor=65, spread_f=1.0)
        mean = sum(k * p for k, p in pmf.items())
        self.assertAlmostEqual(mean, 65, delta=0.3)
        self.assertAlmostEqual(sum(pmf.values()), 1.0, places=6)

    def test_never_surer_than_the_minimum(self):
        from kweather.model import anchored_pmf
        pmf = anchored_pmf([60.0] * 50, anchor=60, spread_f=0.5, min_sd_f=2.8)
        mean = sum(k * p for k, p in pmf.items())
        sd = sum((k - mean) ** 2 * p for k, p in pmf.items()) ** 0.5
        self.assertGreater(sd, 2.6)

    def test_fat_tails_make_big_misses_less_impossible(self):
        from kweather.model import anchored_pmf, prob_in
        thin = anchored_pmf([60.0], anchor=60, spread_f=2.0)
        fat = anchored_pmf([60.0], anchor=60, spread_f=2.0, tail_weight=0.15, tail_scale=2.5)
        self.assertGreater(prob_in(fat, (67, None)), prob_in(thin, (67, None)) * 5)

    def test_anchor_uses_whatever_is_available(self):
        from kweather.model import anchor_high
        w = {"nbm": 0.35, "nws": 0.25, "hrrr": 0.15, "ensembles": 0.25}
        self.assertAlmostEqual(anchor_high({"nbm": 70, "nws": 68, "hrrr": None, "ensembles": 64}, w),
                               (0.35 * 70 + 0.25 * 68 + 0.25 * 64) / 0.85)
        self.assertIsNone(anchor_high({}, w))

    def test_market_probs_add_to_one_and_blend_leans_on_kalshi(self):
        from kweather.model import blend, market_probs
        ms = [{"ticker": "a", "yes_bid": 0.50, "yes_ask": 0.54}, {"ticker": "b", "yes_bid": 0.30, "yes_ask": 0.34},
              {"ticker": "c", "yes_bid": None, "yes_ask": 0.20}]
        mp = market_probs(ms)
        self.assertAlmostEqual(sum(mp.values()), 1.0)
        self.assertAlmostEqual(blend(0.9, mp["a"], 0.3), 0.3 * 0.9 + 0.7 * mp["a"])
        self.assertEqual(blend(0.4, None, 0.3), 0.4)
        self.assertEqual(market_probs([{"ticker": "a", "yes_bid": None, "yes_ask": None},
                                       {"ticker": "b", "yes_bid": None, "yes_ask": None}]), {})

    def test_hourly_highs_and_whats_still_to_come(self):
        from kweather.sources.noaa import highs_from_hourly
        now = datetime(2026, 11, 21, 21, 0, tzinfo=timezone.utc)  # 3 PM in Chicago (UTC-6)
        start = datetime(2026, 11, 21, 6, 0, tzinfo=timezone.utc)  # local midnight
        pairs = [((start + timedelta(hours=h)).timestamp(), 50 + (10 if h == 14 else 0) - (h > 15) * 5)
                 for h in range(48)]
        highs, ahead = highs_from_hourly(pairs, -6, now)
        d = date(2026, 11, 21)
        self.assertEqual(highs[d], 60)
        self.assertEqual(ahead[d], 50)  # the 2 PM peak is already behind us

    def test_late_in_the_day_the_reading_wins(self):
        cfg = load_config()
        cities = [dict(c, enabled=c["name"] == "Chicago") for c in cfg["cities"]]
        cfg = dict(cfg, cities=cities)
        with tempfile.TemporaryDirectory() as d:
            db = DB(os.path.join(d, "t.db"))
            now = datetime(2026, 11, 20, 23, 30, tzinfo=timezone.utc)  # 5:30 PM in Chicago
            up = Updater(cfg, FakeHttp(now, cities), db, now_utc=now)
            up.run()
            self.assertEqual(up.problems, [])
            obs = up.obs_max(cities[[c["name"] for c in cities].index("Chicago")], date(2026, 11, 20))
            a = db.q("SELECT anchor_f FROM weather_blend WHERE market_date='2026-11-20' LIMIT 1")[0]["anchor_f"]
            self.assertGreaterEqual(a, obs)
            self.assertTrue(db.q("SELECT 1 FROM point_forecasts WHERE source='nbm'"))


class DecidedByReading(unittest.TestCase):
    def test_ranges_the_measured_high_has_passed(self):
        from kweather.model import decided_by_reading as d
        self.assertEqual(d((66, 67), 69.1), "no")      # high already past the range
        self.assertIsNone(d((66, 67), 68.9))           # too close to call
        self.assertEqual(d((None, 61), 64), "no")      # "61 or below" can't win
        self.assertEqual(d((70, None), 71.6), "yes")   # "70 or above" already won
        self.assertIsNone(d((70, None), 71.4))
        self.assertIsNone(d((66, 67), None))
