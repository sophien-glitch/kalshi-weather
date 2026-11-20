"""One update: collect -> model -> flag -> settle. Each source can fail on its
own without stopping the rest; failures are listed on the summary page."""
from datetime import date, datetime, timedelta, timezone

from . import MODEL_VERSION
from .config import enabled_cities
from .flag import evaluate
from .model import apply_floor, member_pmf, pmf_summary, prob_in, yes_range
from .sources import nws, openmeteo
from .sources.kalshi import KalshiClient, depth_from_orderbook, parse_market
from .settle import settle_pending
from .bets import grade_bets
from .sports import run_sports
from .props import run_props
from .combos import run_combos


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

    def nws_high(self, city, d):
        r = self.db.q("""SELECT high_f FROM official_forecasts WHERE city=? AND market_date=?
                         ORDER BY fetched_at DESC LIMIT 1""", (city["name"], d.isoformat()))
        return r[0]["high_f"] if r else None

    def model_and_flag(self, run_id, city, markets, today):
        fc = self.cfg["forecast"]
        flagged = 0
        for d in sorted({m["market_date"] for m in markets}):
            highs = self.latest_members(city, d)
            if not highs:
                self.problems.append(f"{city['name']} {nice_date(d)}: no fresh forecast, skipped")
                continue
            pmf = member_pmf(highs, fc["member_spread_f"], float(city.get("bias_f") or 0))
            obs_max = None
            if d == today:
                obs_max = self.obs_max(city, today)
                if obs_max is not None:
                    pmf = apply_floor(pmf, round(obs_max) - fc["obs_floor_margin_f"])
            ctx = {"city": city["name"], "date_str": nice_date(d), "members": len(highs),
                   "summary": pmf_summary(pmf), "nws_high": self.nws_high(city, d),
                   "obs_max": obs_max, "fresh": True}
            for m in [m for m in markets if m["market_date"] == d]:
                rng, note = yes_range(m)
                if note and note not in self.problems:
                    self.problems.append(note)
                if rng is None:
                    continue  # a range type v1 doesn't price
                p_yes = prob_in(pmf, rng)
                for ev in evaluate(m, p_yes, ctx, self.cfg["picks"]):
                    self.db.x("""INSERT INTO evaluations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (run_id, self.now_iso, "weather", city["name"], m["ticker"],
                               m["event_ticker"], d.isoformat(), m["label"], ev["side"], ev["prob"],
                               ev["price"], ev["fee"], ev["ev_cents"], ev["contracts_available"],
                               ev["flagged"], ev["skip_reason"], MODEL_VERSION, ev["reason"]))
                    if ev["flagged"]:
                        flagged += 1 if ev["flagged"] == 1 else 0
                        self.db.x("""INSERT OR IGNORE INTO picks
                            (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                             market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                             stake, model_version, reason, tier)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (self.now_iso, self.now_iso, run_id, "weather", city["name"], m["ticker"],
                             m["event_ticker"], d.isoformat(), m["label"], ev["side"], ev["prob"],
                             ev["price"], ev["fee"], ev["ev_cents"], ev["contracts_available"],
                             int(self.cfg["picks"]["paper_stake"]), MODEL_VERSION, ev["reason"],
                             "likely" if ev["flagged"] == 2 else "edge"))
                        self.db.x("UPDATE picks SET last_flagged_at=? WHERE ticker=? AND side=?",
                                  (self.now_iso, m["ticker"], ev["side"]))
        return flagged

    def record(self, run_id, category, group, m, market_date, ev, model_version):
        """Saves one evaluation, and a practice bet if it's a pick. Used by
        sports and combos; weather saves its own the same way."""
        self.db.x("""INSERT INTO evaluations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (run_id, self.now_iso, category, group, m["ticker"], m["event_ticker"], market_date,
                   m["label"], ev["side"], ev["prob"], ev["price"], ev["fee"], ev["ev_cents"],
                   ev["contracts_available"], ev["flagged"], ev["skip_reason"], model_version, ev["reason"]))
        if ev["flagged"]:
            self.db.x("""INSERT OR IGNORE INTO picks
                (created_at, last_flagged_at, run_id, category, city, ticker, event_ticker,
                 market_date, label, side, prob, price, fee, ev_cents, contracts_available,
                 stake, model_version, reason, tier)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (self.now_iso, self.now_iso, run_id, category, group, m["ticker"], m["event_ticker"],
                 market_date, m["label"], ev["side"], ev["prob"], ev["price"], ev["fee"], ev["ev_cents"],
                 ev["contracts_available"], int(self.cfg["picks"]["paper_stake"]), model_version,
                 ev["reason"], "likely" if ev["flagged"] == 2 else "edge"))
            self.db.x("UPDATE picks SET last_flagged_at=? WHERE ticker=? AND side=?",
                      (self.now_iso, m["ticker"], ev["side"]))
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

    def run(self):
        run_id = self.db.start_run(self.now_iso, "update")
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
            c["forecast_values"] = self.collect_forecasts(run_id, city, days)
            c["readings"] = self.collect_nws(run_id, city, today)
            self.db.commit()
            c["picks"] = self.model_and_flag(run_id, city, markets, today) if markets else 0
            self.db.commit()
        try:
            self.counts["_sports"] = run_sports(self, run_id, self.environ)
        except Exception as e:
            self.problems.append(f"Sports: couldn't finish ({e})")
        self.db.commit()
        try:
            self.counts["_props"] = run_props(self, run_id, self.environ)
        except Exception as e:
            self.problems.append(f"Player props: couldn't finish ({e})")
        self.db.commit()
        # Your open combos come from the last time your bets were graded (an hour ago at most).
        try:
            self.counts["_combos"] = run_combos(self, run_id)
        except Exception as e:
            self.problems.append(f"Combos: couldn't finish ({e})")
        self.db.commit()
        try:
            c = settle_pending(self.db, self.kalshi, self.now, self.cfg)
            self.counts["_settled"] = c
        except Exception as e:
            self.problems.append(f"Couldn't check results ({e})")
        try:
            self.prune_raw()
        except Exception as e:
            self.problems.append(f"Couldn't clear old raw replies ({e})")
        if self.root or self.bets_path:
            try:
                self.counts["_bets"] = grade_bets(self.db, self.kalshi, self.cfg, self.now,
                                                  self.root, self.bets_path)
            except Exception as e:
                self.problems.append(f"Couldn't grade your bets ({e})")
            try:
                from .bet_types import breakdown
                self.counts["_bet_types"] = breakdown(self.db, self.kalshi)
            except Exception as e:
                self.problems.append(f"Couldn't split your bets by kind ({e})")
        self.db.finish_run(run_id, {"problems": self.problems, "counts": self.counts})
        return run_id
