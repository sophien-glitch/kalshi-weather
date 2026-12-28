"""One update: collect -> model -> flag -> settle. Each source can fail on its
own without stopping the rest; failures are listed on the summary page."""
import time
from datetime import date, datetime, timedelta, timezone

from . import MODEL_VERSION
from .config import enabled_cities
from .flag import evaluate
from .model import (decided_by_reading, anchor_high, anchored_pmf, apply_floor, blend, market_probs, member_pmf,
                    min_spread, pmf_summary, prob_in, yes_range)
from .sources import noaa, nws, openmeteo
from .sources.kalshi import KalshiClient, depth_from_orderbook, parse_market
from .settle import settle_pending
from .bets import grade_bets
from .sports import run_sports
from . import closing
from .betnow import rule_set
from .props import run_props
from .combos import run_combos
from . import weather_edges as we
from .longshot import log_longshots


def city_today(city, now_utc):
    return (now_utc + timedelta(hours=city["utc_offset_standard"])).date()


def lst_midnight_utc(city, day):
    """Start of the climate day (local standard time) as a UTC datetime."""
    tz = timezone(timedelta(hours=city["utc_offset_standard"]))
    return datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(timezone.utc)


def nice_date(d):
    return f"{d.strftime('%a %b')} {d.day}"


class Updater:
    def __init__(self, cfg, http, db, now_utc=None, root=None, bets_path=None, environ=None):
        self.cfg, self.http, self.db = cfg, http, db
        self.environ = environ  # None: read keys from the real environment
        self.root, self.bets_path = root, bets_path
        self.now = now_utc or datetime.now(timezone.utc)
        self.now_iso = self.now.isoformat(timespec="seconds")
        self.kalshi = KalshiClient(http, cfg["kalshi"]["base_urls"])
        self.problems = []
        self.counts = {}
        self.weather_notes = {"rules": [], "bias": {}, "warnings": [], "ceiling": {}}
        self._actual = None

    # ---------- collect ----------
    def collect_markets(self, run_id, city, days):
        raw = self.kalshi.open_markets(city["series"])
        self.db.save_raw(run_id, self.now_iso, "kalshi", city["series"], raw)
        markets = [parse_market(m) for m in raw]
        markets = [m for m in markets if m["market_date"] in days]
        need_book = [m["ticker"] for m in markets
                     if m["yes_ask_size"] is None or m["yes_bid_size"] is None]
        if need_book:
            try:
                books = self.kalshi.orderbooks(need_book)
                self.db.save_raw(run_id, self.now_iso, "kalshi_orderbooks", city["series"], books)
                for m in markets:
                    if m["ticker"] in books:
                        ya, na = depth_from_orderbook(books[m["ticker"]])
                        m["yes_ask_size"] = m["yes_ask_size"] if m["yes_ask_size"] is not None else ya
                        m["yes_bid_size"] = m["yes_bid_size"] if m["yes_bid_size"] is not None else na
            except Exception as e:  # depth is optional; picks just show as thin
                self.problems.append(f"{city['name']}: couldn't read order books ({e})")
        for m in markets:
            # You buy No by matching a Yes bid, so Yes-bid size is what's available for No.
            m["no_ask_size"] = m["yes_bid_size"]
        self.db.many(
            "INSERT INTO market_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(run_id, self.now_iso, "weather", city["name"], city["series"], m["ticker"],
              m["event_ticker"], m["market_date"].isoformat(), m["label"], m["strike_type"],
              m["floor"], m["cap"], m["yes_bid"], m["yes_ask"], m["no_bid"], m["no_ask"],
              m["yes_ask_size"], m["no_ask_size"], m["volume"], m["status"]) for m in markets])
        return markets

    def collect_forecasts(self, run_id, city, days):
        got = 0
        for ensemble, candidates in self.cfg["forecast"]["models"].items():
            try:
                name, raw = openmeteo.fetch_model(self.http, city["lat"], city["lon"], candidates)
            except Exception as e:
                self.problems.append(f"{city['name']}: {ensemble} forecast unavailable ({e})")
                continue
            self.db.save_raw(run_id, self.now_iso, "open_meteo", f"{city['name']}|{name}", raw)
            rows = []
            for member, series in openmeteo.member_series(raw):
                highs = openmeteo.daily_highs(series, city["utc_offset_standard"])
                for d in days:
                    if d in highs:
                        rows.append((run_id, self.now_iso, city["name"], city["station"],
                                     d.isoformat(), ensemble, name, member, highs[d]))
            self.db.many("INSERT INTO forecast_members VALUES (?,?,?,?,?,?,?,?,?)", rows)
            got += len(rows)
        return got

    def collect_noaa(self, run_id, city, days):
        """NOAA's blend (NBM), the HRRR and the NWS hourly forecast: each one's
        high for today and tomorrow, and the warmest it still expects today."""
        an = self.cfg["forecast"].get("anchor") or {}
        if not an.get("enabled", True):
            return 0
        off = city["utc_offset_standard"]
        rows = []
        sources = []
        for key, cands in (an.get("noaa_models") or noaa.MODELS).items():
            sources.append((key, lambda c=cands: noaa.fetch_point(self.http, city["lat"], city["lon"], c)))
        sources.append(("nws_hourly", lambda: ("nws_hourly",) + noaa.nws_hourly(self.http, city["lat"], city["lon"])))
        for key, fetch in sources:
            try:
                name, pairs, raw = fetch()
            except Exception as e:
                self.problems.append(f"{city['name']}: {key.upper().replace('_', ' ')} forecast unavailable ({e})")
                continue
            self.db.save_raw(run_id, self.now_iso, f"noaa_{key}", city["name"], raw)
            highs, ahead = noaa.highs_from_hourly(pairs, off, self.now)
            for d in days:
                if d in highs or d in ahead:
                    rows.append((run_id, self.now_iso, city["name"], d.isoformat(), key, name,
                                 highs.get(d), ahead.get(d)))
        self.db.many("INSERT INTO point_forecasts VALUES (?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def collect_nws(self, run_id, city, today):
        try:
            highs, raw = nws.forecast_highs(self.http, city["lat"], city["lon"])
            self.db.save_raw(run_id, self.now_iso, "nws_forecast", city["name"], raw)
            self.db.many("INSERT INTO official_forecasts VALUES (?,?,?,?,?)",
                         [(run_id, self.now_iso, city["name"], d.isoformat(), h)
                          for d, h in highs.items()])
        except Exception as e:
            self.problems.append(f"{city['name']}: NWS forecast unavailable ({e})")
        try:
            start = lst_midnight_utc(city, today).strftime("%Y-%m-%dT%H:%M:%SZ")
            obs, raw = nws.observations(self.http, city["station"], start)
            self.db.save_raw(run_id, self.now_iso, "nws_observations", city["station"], raw)
            self.db.many("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?)",
                         [(run_id, self.now_iso, city["name"], city["station"], t, v) for t, v in obs])
            max6 = []
            for f in (raw or {}).get("features") or []:
                p = f.get("properties") or {}
                v = we.six_hour_max_f(p.get("rawMessage"))
                if v is not None and p.get("timestamp"):
                    max6.append((city["station"], p["timestamp"], v))
            self.db.many("INSERT OR IGNORE INTO obs_max6 VALUES (?,?,?)", max6)
            return len(obs)
        except Exception as e:
            self.problems.append(f"{city['name']}: live readings unavailable ({e})")
            return 0

    # ---------- model + flag ----------
    def latest_members(self, city, d):
        """Newest saved run of each ensemble for this city and day, if fresh enough."""
        max_age = timedelta(hours=self.cfg["forecast"]["max_forecast_age_hours"])
        cutoff = (self.now - max_age).isoformat(timespec="seconds")
        rows = self.db.q(
            """SELECT f.ensemble, f.high_f FROM forecast_members f
               JOIN (SELECT ensemble, MAX(fetched_at) AS ts FROM forecast_members
                     WHERE city=? AND market_date=? AND fetched_at>=? GROUP BY ensemble) l
               ON f.ensemble=l.ensemble AND f.fetched_at=l.ts
               WHERE f.city=? AND f.market_date=?""",
            (city["name"], d.isoformat(), cutoff, city["name"], d.isoformat()))
        return [r["high_f"] for r in rows]

    def obs_max(self, city, today):
        start = lst_midnight_utc(city, today)
        end = start + timedelta(days=1)
        vals = []
        for r in self.db.q("SELECT obs_time, temp_f FROM observations WHERE station=?", (city["station"],)):
            try:
                t = datetime.fromisoformat(r["obs_time"].replace("Z", "+00:00"))
            except (AttributeError, ValueError):
                continue
            if start <= t < end:
                vals.append(r["temp_f"])
        return max(vals) if vals else None

    def obs_confirmed(self, city, today):
        """The warmest temperature at least two of today's readings reached. One
        bad reading can't rule a range out; two in agreement can."""
        start = lst_midnight_utc(city, today)
        end = start + timedelta(days=1)
        vals = []
        for r in self.db.q("SELECT obs_time, temp_f FROM observations WHERE station=?", (city["station"],)):
            try:
                t = datetime.fromisoformat(r["obs_time"].replace("Z", "+00:00"))
            except (AttributeError, ValueError):
                continue
            if start <= t < end and r["temp_f"] is not None:
                vals.append(r["temp_f"])
        return sorted(vals)[-2] if len(vals) >= 2 else None

    def obs_max6(self, city, today):
        """Today's highest 6-hour maximum from the hourly reports' remarks, or None.
        A report at 1 AM local covers 7 PM to 1 AM, so only reports at least 6 hours
        into the climate day count."""
        start = lst_midnight_utc(city, today)
        end = start + timedelta(days=1)
        vals = []
        for r in self.db.q("SELECT obs_time, max6_f FROM obs_max6 WHERE station=?", (city["station"],)):
            try:
                t = datetime.fromisoformat(r["obs_time"].replace("Z", "+00:00"))
            except (AttributeError, ValueError):
                continue
            if start + timedelta(hours=6) <= t < end:
                vals.append(r["max6_f"])
        return max(vals) if vals else None

    def actual_highs(self):
        if self._actual is None:
            self._actual = we._actual_highs(self.db)
        return self._actual

    def city_misses(self, city):
        """The app's own day-before misses for the city (see weather_edges.forecast_misses)."""
        if not hasattr(self, "_misses"):
            self._misses = {}
        if city["name"] not in self._misses:
            fc = self.cfg["forecast"]
            days = max(int((fc.get("learn_bias") or {}).get("days", 30)),
                       int((fc.get("learn_spread") or {}).get("days", 30)))
            self._misses[city["name"]] = we.forecast_misses(self.db, city["name"], city["utc_offset_standard"],
                                                            self.now, days, self.actual_highs())
        return self._misses[city["name"]]

    def city_spread(self, city):
        """The city's learned day-before width in °F, or None (then config.yaml's is used)."""
        ls = self.cfg["forecast"].get("learn_spread") or {}
        if not ls.get("enabled"):
            return None
        sd = we.learned_spread(self.city_misses(city), float(ls.get("prior_f", 2.0)), int(ls.get("min_days", 3)),
                               float(ls.get("shrink_days", 5)), float(ls.get("floor_f", 1.2)),
                               float(ls.get("max_f", 4.0)))
        self.weather_notes.setdefault("spread", {})[city["name"]] = {
            "days": len(self.city_misses(city)), "used": round(sd, 2) if sd is not None else None}
        return sd

    def city_offsets(self, city, default):
        """Official high minus the best reading so far, learned for the city's station."""
        oh = self.cfg["forecast"].get("official_high") or {}
        if not oh.get("learn"):
            return default
        gaps, per_day = we.reading_gaps(self.db, city, city["utc_offset_standard"], self.now,
                                        int(oh.get("days", 60)), self.actual_highs())
        five = {int(k): float(v) for k, v in (oh.get("vs_five_minute") or we.FIVE_MINUTE_OFFSETS).items()}
        offs, kind = we.station_offsets(gaps, per_day, default, five, float(oh.get("shrink_days", 10)))
        self.weather_notes.setdefault("offsets", {})[city["name"]] = {
            "kind": kind, "days": sum(gaps.values()), "readings_per_day": per_day,
            "offsets": {k: round(v, 2) for k, v in offs.items()}}
        return offs

    def city_bias(self, city):
        """°F added to the city's forecasts: config.yaml's bias_f plus what the
        app has learned from its own misses (when that's turned on)."""
        fixed = float(city.get("bias_f") or 0)
        lb = self.cfg["forecast"].get("learn_bias") or {}
        if not lb.get("enabled"):
            return fixed
        misses = self.city_misses(city)
        learned = we.learned_bias(misses, int(lb.get("min_days", 7)), float(lb.get("shrink_days", 5)),
                                  float(lb.get("max_f", 4)))
        avg = sum(m for _, m in misses) / len(misses) if misses else None
        self.weather_notes["bias"][city["name"]] = {"days": len(misses), "avg_miss": avg, "used": learned}
        return fixed + learned

    def nws_high(self, city, d):
        r = self.db.q("""SELECT high_f FROM official_forecasts WHERE city=? AND market_date=?
                         ORDER BY fetched_at DESC LIMIT 1""", (city["name"], d.isoformat()))
        return r[0]["high_f"] if r else None

    def point_highs(self, city, d):
        """Newest fresh high and rest-of-day max from each NOAA source."""
        max_age = timedelta(hours=self.cfg["forecast"]["max_forecast_age_hours"])
        cutoff = (self.now - max_age).isoformat(timespec="seconds")
        out = {}
        for r in self.db.q("""SELECT source, high_f, rest_max_f FROM point_forecasts
                              WHERE city=? AND market_date=? AND fetched_at>=?
                              ORDER BY fetched_at""", (city["name"], d.isoformat(), cutoff)):
            out[r["source"]] = (r["high_f"], r["rest_max_f"])
        return out

    def model_and_flag(self, run_id, city, markets, today):
        """v2: the middle of the forecast comes from NOAA's best same-day forecasts
        (NBM, NWS, HRRR) more than from the big ensembles, which ran several degrees
        cold; the spread is never narrower than forecasts have earned; and the
        chance used for picks leans on Kalshi's own price, which has been more
        accurate than the app's forecast alone."""
        fc = self.cfg["forecast"]
        an = fc.get("anchor") or {}
        weights = an.get("weights") or {"nbm": 0.35, "nws": 0.25, "hrrr": 0.15, "ensembles": 0.25}
        bl = self.cfg.get("blend") or {}
        use_blend = bl.get("enabled", True)
        app_w = float(bl.get("app_weight", 0.3))
        bump = float(fc.get("obs_peak_bump_f", 0.5))
        oh = fc.get("official_high") or {}
        use_official = bool(oh.get("enabled"))
        offsets = {int(k): float(v) for k, v in (oh.get("vs_hourly") or we.DEFAULT_OFFSETS).items()}
        cl = fc.get("ceiling") or {}
        pc = self.cfg["picks"]
        # Weather has its own floor on price: in the Nov 28 backtest, the app's
        # weather bets under 20c won 8% of the time and lost money.
        wx_picks = dict(pc, min_price_cents=float(pc.get("weather_min_price_cents", pc.get("min_price_cents", 10))))
        bias = self.city_bias(city)
        if use_official:
            offsets = self.city_offsets(city, offsets)
        learned_sd = self.city_spread(city)
        table = None
        flagged = 0
        for d in sorted({m["market_date"] for m in markets}):
            highs = self.latest_members(city, d)
            pts = self.point_highs(city, d) if an.get("enabled", True) else {}
            if not highs and not pts:
                self.problems.append(f"{city['name']} {nice_date(d)}: no fresh forecast, skipped")
                continue
            ens_mean = sum(highs) / len(highs) if highs else None
            nws_day = self.nws_high(city, d)
            full = {"nbm": (pts.get("nbm") or (None, None))[0], "hrrr": (pts.get("hrrr") or (None, None))[0],
                    "nws": nws_day if nws_day is not None else (pts.get("nws_hourly") or (None, None))[0],
                    "ensembles": ens_mean}
            anchor = anchor_high(full, weights) if an.get("enabled", True) else None
            forecast_anchor = anchor  # saved for learning the city's bias: before readings or bias
            obs_max = confirmed = max6 = rest_anchor = None
            local = self.now + timedelta(hours=city["utc_offset_standard"])
            if d == today:
                obs_max = self.obs_max(city, today)
                confirmed = self.obs_confirmed(city, today)
                max6 = self.obs_max6(city, today)
                rest = {"nbm": (pts.get("nbm") or (None, None))[1], "hrrr": (pts.get("hrrr") or (None, None))[1],
                        "nws": (pts.get("nws_hourly") or (None, None))[1]}
                rest_anchor = anchor_high(rest, weights)
                if not use_official:
                    if obs_max is not None and rest_anchor is not None:
                        # The final high is whichever is warmer: what's been seen, or what's still to come.
                        anchor = max(obs_max + bump, rest_anchor)
                    elif obs_max is not None and anchor is not None:
                        anchor = max(anchor, obs_max + bump)
            sd = min_spread(fc.get("min_spread_f") or {}, (d - today).days, local.hour)
            if learned_sd is not None and (d - today).days >= 1:
                sd = learned_sd  # the city's own day-before misses, not one width for every city
            spread_args = (fc["member_spread_f"], sd if an.get("enabled", True) else 0.0,
                           float(fc.get("tail_weight", 0.0)), float(fc.get("tail_scale", 2.5)))
            seen = None
            if use_official and (obs_max is not None or max6 is not None):
                # What's still to come (the forecast for the rest of the day, or the whole day's
                # if there's none), and what's already happened (the best reading plus the usual
                # gap to the official high). The final high is the warmer of the two.
                future = anchored_pmf(highs, rest_anchor if rest_anchor is not None else anchor,
                                      *spread_args, bias)
                seen = we.official_pmf(obs_max, max6, offsets)
                pmf = we.combine_max(seen, future)
                if cl.get("enabled"):
                    if table is None:
                        table = we.ceiling_table(self.db, city, city["utc_offset_standard"], self.now,
                                                 int(cl.get("days", 60)), actual=self.actual_highs())
                    best = max(v for v in (obs_max, max6) if v is not None)
                    past, n = we.ceiling_pmf(table, local.hour, best, int(cl.get("min_days", 15)))
                    if past:
                        w = min(float(cl.get("max_weight", 0.5)), n / (n + float(cl.get("shrink_days", 20))))
                        pmf = we.mix(past, pmf, w)
                        self.weather_notes["ceiling"][city["name"]] = {"hour": local.hour, "days": n,
                                                                       "weight": round(w, 2)}
                    pmf = apply_floor(pmf, round(best) - fc["obs_floor_margin_f"])
            else:
                pmf = anchored_pmf(highs, anchor, *spread_args, bias)
                if obs_max is not None:
                    pmf = apply_floor(pmf, round(obs_max) - fc["obs_floor_margin_f"])
            if seen is not None:
                # The page's "middle": the most likely official high.
                anchor = max(pmf, key=pmf.get)
            day_markets = [m for m in markets if m["market_date"] == d]
            mkt = market_probs(day_markets) if use_blend else {}
            base_ctx = {"city": city["name"], "date_str": nice_date(d), "members": len(highs),
                        "summary": pmf_summary(pmf), "nws_high": nws_day,
                        "nbm_high": full["nbm"], "hrrr_high": full["hrrr"], "anchor": anchor,
                        "obs_max": obs_max, "max6": max6, "bias": bias, "fresh": True}
            for m in day_markets:
                rng, note = yes_range(m)
                if note and note not in self.problems:
                    self.problems.append(note)
                if rng is None:
                    continue  # a range type the app doesn't price
                app_yes = prob_in(pmf, rng)
                mkt_yes = mkt.get(m["ticker"])
                p_yes = blend(app_yes, mkt_yes, app_w)
                ctx = dict(base_ctx, app_yes=app_yes, market_yes=mkt_yes)
                # Already settled by what's been measured today: don't let Kalshi's
                # leftover price keep a lost range alive (or a won one in doubt).
                done = decided_by_reading(rng, confirmed, float(fc.get("decided_margin_f", 1.5)))
                if done:
                    p_yes = 0.99 if done == "yes" else 0.01
                    self.db.x("INSERT INTO decided_today VALUES (?,?,?,?,?)",
                              (run_id, m["ticker"], d.isoformat(), done, confirmed))
                self.db.x("INSERT INTO weather_blend VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (run_id, self.now_iso, city["name"], m["ticker"], d.isoformat(), app_yes,
                           mkt_yes, p_yes, forecast_anchor, MODEL_VERSION))
                for ev in evaluate(m, p_yes, ctx, wx_picks):
                    flagged += self.record(run_id, "weather", city["name"], m, d.isoformat(), ev, MODEL_VERSION)
        return flagged

    def record(self, run_id, category, group, m, market_date, ev, model_version):
        """Saves one evaluation, and a practice bet if it's a pick. Used by
        sports and combos; weather saves its own the same way."""
        if ev["flagged"]:
            # Dec 24 (her yes): practice kinds she stopped log no new picks.
            gone = closing.practice_stopped({"category": category, "side": ev["side"], "price": ev["price"],
                                             "reason": ev["reason"]}, self.cfg, self.now_iso)
            # A pick already logged keeps going as before (it may be on Bet now or in Skipped).
            if gone and not self.db.q("SELECT 1 FROM picks WHERE ticker=? AND side=?", (m["ticker"], ev["side"])):
                ev = dict(ev, flagged=0, skip_reason=f"practice stopped: {gone}")
        side_bid = m.get("yes_bid") if ev["side"] == "yes" else m.get("no_bid")
        self.db.x("""INSERT INTO evaluations (run_id, evaluated_at, category, city, ticker, event_ticker,
                     market_date, label, side, prob, price, fee, ev_cents, contracts_available, flagged,
                     skip_reason, model_version, reason, odds_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (run_id, self.now_iso, category, group, m["ticker"], m["event_ticker"], market_date,
                   m["label"], ev["side"], ev["prob"], ev["price"], ev["fee"], ev["ev_cents"],
                   ev["contracts_available"], ev["flagged"], ev["skip_reason"], model_version, ev["reason"],
                   ev.get("odds_at")))
        if m.get("starts_at"):
            closing.save_start(self.db, m["ticker"], m["starts_at"])  # for the closing price check
        if ev["flagged"]:
            self.db.x("""INSERT OR IGNORE INTO picks
                (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                 market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                 stake, model_version, reason, tier, odds_at, sell_price, rule_set)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (self.now_iso, self.now_iso, run_id, category, group, m["ticker"], m["event_ticker"],
                 market_date, m["label"], ev["side"], ev["prob"], ev["price"], ev["fee"], ev["ev_cents"],
                 ev["contracts_available"], int(self.cfg["picks"]["paper_stake"]), model_version,
                 ev["reason"], "likely" if ev["flagged"] == 2 else "edge", ev.get("odds_at"), side_bid,
                 rule_set(self.cfg)))
            self.db.x("UPDATE picks SET last_flagged_at=? WHERE ticker=? AND side=?",
                      (self.now_iso, m["ticker"], ev["side"]))
            if ev["flagged"] == 1:
                # A smaller bet that now clears the full bar is a full pick from here on.
                self.db.x("UPDATE picks SET tier='edge' WHERE ticker=? AND side=? AND tier IN ('smaller','eight','paused')",
                          (m["ticker"], ev["side"]))
            return 1 if ev["flagged"] == 1 else 0
        return 0

    # ---------- run ----------
    def prune_raw(self):
        days = self.cfg.get("keep_raw_days") or 0
        if days > 0:
            cutoff = (self.now - timedelta(days=days)).isoformat(timespec="seconds")
            n = self.db.prune_raw(cutoff)
            if n:
                self.counts["_pruned"] = {"raw_replies": n}

    def tick(self, label):
        """Print how long the part that just finished took, as it finishes, so the
        update log shows where the time goes. Log lines only; changes nothing else."""
        now = time.monotonic()
        if getattr(self, "_t_start", None) is None:
            self._t_start = self._t_last = now
            return
        print(f"[time] {label}: {now - self._t_last:.0f}s (total {now - self._t_start:.0f}s)", flush=True)
        self._t_last = now

    def run(self):
        self.tick("start")
        run_id = self.db.start_run(self.now_iso, "update")
        we.setup(self.db)
        for city in enabled_cities(self.cfg):
            today = city_today(city, self.now)
            days = {today, today + timedelta(days=1)}
            c = self.counts.setdefault(city["name"], {})
            try:
                markets = self.collect_markets(run_id, city, days)
            except Exception as e:
                self.problems.append(f"{city['name']}: Kalshi prices unavailable ({e})")
                markets = []
            c["markets"] = len(markets)
            self.tick(f"{city['name']}: Kalshi markets")
            if markets:
                try:
                    warn, status = we.check_rules(self.db, city, markets, self.now_iso)
                    self.weather_notes["warnings"].extend(warn)
                    if status:
                        self.weather_notes["rules"].append(status)
                except Exception as e:
                    self.problems.append(f"{city['name']}: couldn't check Kalshi's rules ({e})")
                try:
                    c["long_shots"] = log_longshots(self, city, markets, today)
                except Exception as e:
                    self.problems.append(f"{city['name']}: long-shot test couldn't run ({e})")
            self.tick(f"{city['name']}: rules and long shots")
            c["forecast_values"] = self.collect_forecasts(run_id, city, days)
            self.tick(f"{city['name']}: forecasts")
            c["noaa_values"] = self.collect_noaa(run_id, city, days)
            self.tick(f"{city['name']}: NOAA")
            c["readings"] = self.collect_nws(run_id, city, today)
            self.db.commit()
            self.tick(f"{city['name']}: weather readings")
            c["picks"] = self.model_and_flag(run_id, city, markets, today) if markets else 0
            self.db.commit()
            self.tick(f"{city['name']}: weather picks")
        try:
            self.counts["_sports"] = run_sports(self, run_id, self.environ)
        except Exception as e:
            self.problems.append(f"Sports: couldn't finish ({e})")
        self.tick("Sports games")
        self.db.commit()
        try:
            self.counts["_props"] = run_props(self, run_id, self.environ)
        except Exception as e:
            self.problems.append(f"Player props: couldn't finish ({e})")
        self.tick("Player props")
        self.db.commit()
        try:
            from .digest import hidden_kinds
            from .topup import top_up
            self.counts["_smaller"] = top_up(self, run_id, hidden_kinds(self.cfg))
        except Exception as e:
            self.problems.append(f"Smaller bets: couldn't finish ({e})")
        self.tick("Smaller bets")
        self.db.commit()
        try:
            from .props import record_safer_lines
            self.counts["_safer_practice"] = record_safer_lines(self)
        except Exception as e:
            self.problems.append(f"Safer-line practice: couldn't finish ({e})")
        self.tick("Safer-line practice")
        self.db.commit()
        try:
            from .waiting_practice import record_waiting
            self.counts["_waiting_practice"] = record_waiting(self)
        except Exception as e:
            self.problems.append(f"Waiting-order practice: couldn't finish ({e})")
        self.tick("Waiting-order practice")
        self.db.commit()
        try:
            # Dec 28 (her yes): buy now vs post 2c lower, for tagged picks on Bet now.
            from .exec_test import enroll as exec_enroll, grade as exec_grade
            self.counts["_exec_test"] = {"enrolled": exec_enroll(self, run_id), "graded": exec_grade(self)}
        except Exception as e:
            self.problems.append(f"Buy now vs post 2¢ lower test: couldn't finish ({str(e)[:120]})")
        self.tick("Buy now vs post 2c lower test")
        self.db.commit()
        try:
            from .hourly_practice import record_hourly
            self.counts["_hourly_practice"] = record_hourly(self)
        except Exception as e:
            self.problems.append(f"Hourly weather practice: couldn't finish ({e})")
        try:
            from .hourly_practice import record_live
            self.counts["_hourly_live"] = record_live(self)
        except Exception as e:
            self.problems.append(f"Hourly weather at real prices: couldn't finish ({e})")
        self.tick("Hourly weather practice")
        self.db.commit()
        try:
            from .wx_practice import record as record_wx
            self.counts["_wx_practice"] = record_wx(self)
        except Exception as e:
            self.problems.append(f"Weather sources practice: couldn't finish ({str(e)[:120]})")
        self.tick("Weather sources practice")
        self.db.commit()
        try:
            from .sure5 import record_sure5
            self.counts["_sure5"] = record_sure5(self, run_id)
        except Exception as e:
            self.problems.append(f"Five sure things practice combo: couldn't finish ({e})")
        self.tick("Five sure things combo")
        self.db.commit()
        try:
            from .polymarket import run as run_polymarket
            self.counts["_polymarket"] = run_polymarket(self)
        except Exception as e:
            self.problems.append(f"Polymarket practice: couldn't finish ({e})")
        self.tick("Polymarket check")
        self.db.commit()
        try:
            from .new_sources import run as run_new_sources
            self.counts["_new_sources"] = run_new_sources(self)
        except Exception as e:
            self.problems.append(f"New sources practice: couldn't finish ({str(e)[:120]})")
        self.tick("New sources practice")
        self.db.commit()
        try:
            from .kind_tests import run as run_kind_tests
            self.counts["_kind_tests"] = run_kind_tests(self)
        except Exception as e:
            self.problems.append(f"Practice kind tests: couldn't finish ({str(e)[:120]})")
        self.tick("Practice kind tests")
        self.db.commit()
        # Your open combos come from the last time your bets were graded (an hour ago at most).
        try:
            self.counts["_combos"] = run_combos(self, run_id)
        except Exception as e:
            self.problems.append(f"Combos: couldn't finish ({e})")
        self.tick("Combos")
        self.db.commit()
        try:
            from .tennis import run_tennis
            self.counts["_tennis"] = run_tennis(self, self.now_iso)
        except Exception as e:
            self.problems.append(f"Tennis comeback test: couldn't finish ({e})")
        self.tick("Tennis test")
        self.db.commit()
        try:
            from .marks import mark_open_picks
            self.counts["_marks"] = mark_open_picks(self.db, self.kalshi, self.now_iso)
        except Exception as e:
            self.problems.append(f"Couldn't check where waiting picks stand ({e})")
        self.tick("Waiting picks")
        try:
            c = settle_pending(self.db, self.kalshi, self.now, self.cfg)
            self.counts["_settled"] = c
        except Exception as e:
            self.problems.append(f"Couldn't check results ({e})")
        self.tick("Results (settling)")
        try:
            # Dec 25 (her "sure"): every combo the app priced, scored at Kalshi's real price.
            from . import combo_test
            combo_test.collect(self.db)
            self.counts["_combo_test"] = combo_test.settle(self.db, self.kalshi, self.now)
        except Exception as e:
            self.problems.append(f"Combo test: couldn't check results ({e})")
        self.tick("Combo test")
        try:
            # Dec 26 (her "Yes and yes and yes"): NBA and NFL spreads and totals at Kalshi's real price.
            from . import game_lines
            self.counts["_game_lines"] = game_lines.run(self, run_id)
        except Exception as e:
            self.problems.append(f"Spreads and totals test: skipped ({str(e)[:120]})")
        self.tick("Spreads and totals test")
        try:
            self.prune_raw()
        except Exception as e:
            self.problems.append(f"Couldn't clear old raw replies ({e})")
        self.tick("Clearing old replies")
        if self.root or self.bets_path:
            try:
                self.counts["_bets"] = grade_bets(self.db, self.kalshi, self.cfg, self.now,
                                                  self.root, self.bets_path)
            except Exception as e:
                self.problems.append(f"Couldn't grade your bets ({e})")
            self.tick("Grading your bets")
            try:
                from .bet_types import breakdown
                self.counts["_bet_types"] = breakdown(self.db, self.kalshi)
            except Exception as e:
                self.problems.append(f"Couldn't split your bets by kind ({e})")
            self.tick("Splitting bets by kind")
        try:
            from .gameday import refresh as gameday_refresh
            self.counts["_gameday"] = gameday_refresh(self)
        except Exception as e:
            self.problems.append(f"Couldn't match your bets to today's games ({e})")
        self.tick("Game day matching")
        try:
            # Dec 27 (audit fix 3, her yes): the score when you bought, for bets bought in a game.
            from .bet_scores import run as bet_scores_run
            self.counts["_bet_scores"] = bet_scores_run(self)
        except Exception as e:
            self.problems.append(f"Couldn't look up the score when you bought ({str(e)[:100]})")
        self.tick("Score when you bought")
        try:
            from .ingame import record as ingame_record
            self.counts["_ingame_practice"] = ingame_record(self)
        except Exception as e:
            self.problems.append(f"Couldn't save in-game practice chances ({e})")
        self.tick("In-game practice")
        try:
            from .ingame_fav import record as fav_record
            self.counts["_ingame_favorites"] = fav_record(self)
        except Exception as e:
            self.problems.append(f"Couldn't log basketball favorites during games ({e})")
        self.tick("Basketball favorites practice")
        try:
            from .ingame_half import record as half_record
            self.counts["_second_halves"] = half_record(self)
        except Exception as e:
            self.problems.append(f"Couldn't log basketball second halves ({e})")
        self.tick("Second-half practice")
        try:
            from .college_form import record as form_record
            self.counts["_college_games"] = form_record(self)
            from .college_form import record_practice as form_practice
            self.counts["_college_form_practice"] = form_practice(self)
        except Exception as e:
            self.problems.append(f"Couldn't save finished college games ({e})")
        self.tick("College results")
        try:
            from .longshot import grade_longshots
            self.counts["_long_shots"] = grade_longshots(self.db, self.cfg, self.now_iso)
        except Exception as e:
            self.problems.append(f"Couldn't grade the long-shot test ({e})")
        self.tick("Long-shot grading")
        self.counts["_weather"] = self.weather_notes
        self.db.finish_run(run_id, {"problems": self.problems, "counts": self.counts})
        return run_id
