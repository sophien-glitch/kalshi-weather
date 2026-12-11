"""Made-up but realistic responses for every data source, so the whole app can
be tried (and tested) with no internet. Shapes follow each service's docs:
Kalshi prices as "0.3100" strings and counts as "120.00", Open-Meteo members
as temperature_2m_memberNN, NWS readings in °C."""
import math
import random
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .http import HttpError
from .sources.kalshi import MONTHS, event_date

MONTH_NAMES = {v: k for k, v in MONTHS.items()}

# What the made-up weather does for each city: (typical high, market lean).
# A market lean of -1.5 means the made-up crowd expects 1.5°F cooler than the
# forecasts do, which is what creates picks in the demo.
CITY_SETUP = {
    "KXHIGHNY": ("New York", 52, -3.0, 40.7789, -73.9692, "KNYC"),
    "KXHIGHCHI": ("Chicago", 41, 0.4, 41.7861, -87.7522, "KMDW"),
    "KXHIGHMIA": ("Miami", 79, 0.0, 25.7881, -80.3169, "KMIA"),
    "KXHIGHAUS": ("Austin", 68, 1.0, 30.1831, -97.6799, "KAUS"),
    "KXHIGHDEN": ("Denver", 50, -1.0, 39.8466, -104.6562, "KDEN"),
}


# Made-up games: (series, away code, home code, away label, home label,
# away full name, home full name, home team's true chance, Kalshi crowd lean on home).
GAMES = [
    ("KXNFLGAME", "KC", "JAC", "Kansas City", "Jacksonville", "Kansas City Chiefs",
     "Jacksonville Jaguars", 0.38, 0.0),
    ("KXNFLGAME", "NYG", "PHI", "New York", "Philadelphia", "New York Giants",
     "Philadelphia Eagles", 0.78, -0.08),   # Kalshi too low on Philadelphia: a pick
    ("KXNBAGAME", "ATL", "NYK", "Atlanta", "New York", "Atlanta Hawks", "New York Knicks", 0.66, 0.01),
    ("KXNBAGAME", "LAL", "BOS", "Los Angeles L", "Boston", "Los Angeles Lakers",
     "Boston Celtics", 0.61, 0.0),
]
ODDS_SPORT = {"americanfootball_nfl": "KXNFLGAME", "basketball_nba": "KXNBAGAME"}

# Made-up players for the props demo: (game series, home code, Kalshi prop series,
# SportsGameOdds statID, name, line, the books' over chance, Kalshi's crowd lean on Yes).
PROPS = [
    ("KXNBAGAME", "NYK", "KXNBAPTS", "points", "Marcus Hale", 24.5, 0.55, -0.12),  # Kalshi too low: a pick
    ("KXNBAGAME", "BOS", "KXNBAREB", "rebounds", "Tomás Rivera Jr.", 9.5, 0.48, 0.01),
    ("KXNFLGAME", "PHI", "KXNFLPASSYDS", "passing_yards", "Dante Brooks", 249.5, 0.50, 0.02),
]
PROP_WORDS = {"points": "points", "rebounds": "rebounds", "passing_yards": "passing yards", "assists": "assists"}
# A bench player Kalshi lists but no sportsbook does (priced from recent games):
# (game series, home code, Kalshi prop series, stat, name, Kalshi's chance at 2+).
BENCH = [("KXNBAGAME", "BOS", "KXNBAAST", "assists", "Neil Bench", 0.30)]
# Made-up recent games, by team: (ESPN team name, abbreviation, [(player, minutes, {stat: average})]).
ROSTERS = {
    "NYK": ("New York Knicks", [("Marcus Hale", 34, {"points": 25.5}), ("Jalen Cross", 31, {"points": 18})]),
    "BOS": ("Boston Celtics", [("Tomás Rivera Jr.", 30, {"rebounds": 9.5}), ("Neil Bench", 17, {"assists": 1.0})]),
    "PHI": ("Philadelphia Eagles", [("Dante Brooks", None, {"passing_yards": 245}),
                                    ("Wade Runner", None, {"receiving_yards": 70, "receptions": 5, "targets": 7})]),
}
NFL_WEEK = 11
SGO_LEAGUE = {"NBA": "KXNBAGAME", "NFL": "KXNFLGAME"}


def _seed(*parts):
    return zlib.crc32("|".join(str(p) for p in parts).encode())


def _cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


class FakeHttp:
    def __init__(self, now_utc, cities, reject_models=("gfs025",)):
        self.now = now_utc
        self.cities = {c["series"]: c for c in cities}
        self.by_station = {c["station"]: c for c in cities}
        self.reject_models = set(reject_models)  # proves the "try the next name" fallback works
        self.calls = []

    # center of the actual weather for a city/day, stable across runs
    def _center(self, series, d):
        base = CITY_SETUP.get(series, ("?", 55, 0, 0, 0, ""))[1]
        rnd = random.Random(_seed("center", series, d))
        return base + rnd.uniform(-4, 4)

    def _offset(self, series):
        return self.cities[series]["utc_offset_standard"]

    def _today(self, series):
        return (self.now + timedelta(hours=self._offset(series))).date()

    def get_json(self, url, params=None, headers=None):
        self.calls.append(url)
        params = params or {}
        host, path = urlparse(url).netloc, urlparse(url).path
        if "kalshi" in host:
            return self._kalshi(path, params)
        if "sportsgameodds" in host:
            return self._sgo(params or {}, headers or {})
        if "the-odds-api" in host:
            return self._odds(path, params.get("bookmakers"))
        if "espn.com" in host:
            return self._espn(path, params)
        if "open-meteo" in host and path.endswith("/forecast"):
            return self._kickoff_weather(params)
        if "open-meteo" in host:
            return self._openmeteo(params)
        if "weather.gov" in host:
            return self._nws(url, path, params)
        if "polymarket" in host and path.endswith("/events"):
            return self._polymarket()
        raise HttpError(url, 404, "demo has no data for this address")

    def get_raw(self, url, params=None, headers=None):
        self.calls.append(url)
        if "official.nba.com" in url:
            d = self._game_day()
            return (f'<a href="https://ak-static.cms.nba.com/referee/injury/Injury-Report_{d.isoformat()}'
                    '_05_00PM.pdf">5:00 PM</a>').encode()
        if "ak-static.cms.nba.com" in url:
            return demo_injury_pdf(self._game_day())
        raise HttpError(url, 404, "demo has no data for this address")

    # ---------- Polymarket (practice second opinion on NBA props) ----------
    def _polymarket(self):
        """One made-up game's prop prices, in Polymarket's shape: one line it trades, one it doesn't."""
        out = []
        for i in range(3):
            d = (self._game_day() + timedelta(days=i)).isoformat()
            out.append({"slug": f"nba-atl-nyk-{d}", "markets": [
                {"question": "Marcus Hale: Points O/U 24.5", "sportsMarketType": "points", "line": 24.5,
                 "bestBid": 0.47, "bestAsk": 0.5, "slug": f"nba-atl-nyk-{d}-points-marcus-hale-24pt5"},
                {"question": "Tomás Rivera Jr.: Rebounds O/U 11.5", "sportsMarketType": "rebounds",
                 "line": 11.5, "bestBid": None, "bestAsk": 0.6, "slug": f"nba-lal-bos-{d}-rebounds"}]})
        return out

    # ---------- ESPN (recent games, injuries) ----------
    def _espn(self, path, params):
        nba = "/basketball/nba/" in path
        if path.endswith("/injuries"):
            if nba:
                return {"injuries": [
                    {"displayName": "New York Knicks", "injuries": [
                        {"status": "Out", "shortComment": "Cross (ankle) is out for Saturday's game.",
                         "athlete": {"displayName": "Jalen Cross", "position": {"abbreviation": "F"}}}]},
                    {"displayName": "Boston Celtics", "injuries": [
                        {"status": "Day-To-Day", "shortComment": "Rivera will be on a minutes restriction.",
                         "athlete": {"displayName": "Tomás Rivera Jr.", "position": {"abbreviation": "C"}}}]}]}
            return {"injuries": [{"displayName": "Philadelphia Eagles", "injuries": [
                {"status": "Out", "shortComment": "Runner (hamstring) won't play Sunday.",
                 "athlete": {"displayName": "Wade Runner", "position": {"abbreviation": "WR"}}}]}]}
        if path.endswith("/summary"):
            return self._espn_summary(params["event"])
        # scoreboard
        if nba:
            d = datetime.strptime(str(params["dates"]), "%Y%m%d").date()
            back = (self._game_day() - d).days
            if back <= 0:
                start = f"{(self._game_day() + timedelta(days=2)).isoformat()}T00:20:00Z"
                return {"events": [self._espn_event(f"up{g[2]}", start, g[6], g[5], g[2], g[1], False, 2)
                                   for g in GAMES if g[0] == "KXNBAGAME"] if back == 0 else []}
            home = "NYK" if back % 2 == 0 else "BOS"
            gid = f"nba{d.strftime('%Y%m%d')}{home}"
            return {"events": [self._espn_event(gid, f"{d.isoformat()}T00:30:00Z", ROSTERS[home][0],
                                                "Demo Opponents", home, "OPP", True, 2)]}
        week = int(params.get("week") or NFL_WEEK)
        if week >= NFL_WEEK:
            start = f"{(self._game_day() + timedelta(days=2)).isoformat()}T00:20:00Z"
            evs = [self._espn_event(f"up{g[2]}", start, g[6], g[5], g[2], g[1], False, 2)
                   for g in GAMES if g[0] == "KXNFLGAME"]
            return {"week": {"number": NFL_WEEK}, "season": {"type": 2, "year": 2026}, "events": evs}
        d = self._game_day() - timedelta(days=7 * (NFL_WEEK - week))
        return {"week": {"number": week}, "season": {"type": 2, "year": 2026},
                "events": [self._espn_event(f"nflw{week}PHI", f"{d.isoformat()}T18:00:00Z",
                                            "Philadelphia Eagles", "Demo Opponents", "PHI", "OPP", True, 2)]}

    @staticmethod
    def _espn_event(gid, start, home, away, hab, aab, done, stype):
        ev = {"id": gid, "date": start, "season": {"type": stype},
              "status": {"type": {"completed": done}},
              "competitions": [{"competitors": [
                  {"homeAway": "home", "team": {"abbreviation": hab, "displayName": home}},
                  {"homeAway": "away", "team": {"abbreviation": aab, "displayName": away}}]}]}
        if not done:
            # Upcoming games carry the point spread and total, like ESPN's real scoreboard.
            nba = str(home).endswith(("Knicks", "Celtics", "Hawks", "Lakers"))
            spread, total = (11.5, 231.5) if nba else (3.5, 44.5)
            ev["competitions"][0]["odds"] = [{"details": f"{hab} -{spread}", "overUnder": total}]
            ev["competitions"][0]["venue"] = {"indoor": False}
        return ev

    def _espn_summary(self, gid):
        home = gid[-3:]
        team_name, players = ROSTERS[home]
        rnd = random.Random(_seed("box", gid))
        if gid.startswith("nba"):
            keys = ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted",
                    "threePointFieldGoalsMade-threePointFieldGoalsAttempted", "rebounds", "assists"]
            ath = []
            for i, (name, mins, avg) in enumerate(players):
                pts = max(0, round(rnd.gauss(avg.get("points", 6), 5)))
                reb = max(0, round(rnd.gauss(avg.get("rebounds", 3), 2.5)))
                ast = sum(1 for _ in range(6) if rnd.random() < avg.get("assists", 2.5) / 6)
                m = max(1, round(rnd.gauss(mins, 3)))
                ath.append({"athlete": {"id": f"{home}{i}", "displayName": name, "position": {"abbreviation": "F"}},
                            "didNotPlay": False,
                            "stats": [str(m), str(pts), "5-11", f"{rnd.randint(0, 3)}-6", str(reb), str(ast)]})
            groups = [{"keys": keys, "athletes": ath}]
        else:
            qb, wr = players
            groups = [
                {"name": "passing", "keys": ["completions/passingAttempts", "passingYards"],
                 "athletes": [{"athlete": {"id": "PHI0", "displayName": qb[0]},
                               "stats": ["20/31", str(round(rnd.gauss(qb[2]["passing_yards"], 45)))]}]},
                {"name": "receiving", "keys": ["receptions", "receivingYards", "receivingTargets"],
                 "athletes": [{"athlete": {"id": "PHI1", "displayName": wr[0]},
                               "stats": [str(rnd.randint(3, 7)), str(round(rnd.gauss(70, 20))), "7"]}]}]
        return {"boxscore": {"players": [{"team": {"abbreviation": home, "displayName": team_name},
                                          "statistics": groups}]}}

    # ---------- Kalshi ----------
    def _event_markets(self, series, d, settled):
        center = self._center(series, d)
        lean = CITY_SETUP.get(series, ("", 0, 0))[2]
        crowd = center + lean
        c = int(round(center))
        evt = f"{series}-{d.year % 100:02d}{MONTH_NAMES[d.month]}{d.day:02d}"
        rnd = random.Random(_seed("mk", series, d))
        specs = [("less", None, c - 4, f"{c - 5}° or below")]
        for a in range(c - 4, c + 4, 2):
            specs.append(("between", a, a + 1, f"{a}° to {a + 1}°"))
        specs.append(("greater", c + 3, None, f"{c + 4}° or above"))
        actual = round(center + random.Random(_seed("actual", series, d)).gauss(0, 1.2))
        out = []
        for st, fl, cp, label in specs:
            sd = 2.3
            if st == "less":
                p = _cdf((cp - 0.5 - crowd) / sd)
                tick = f"{evt}-T{cp}"
            elif st == "greater":
                p = 1 - _cdf((fl + 0.5 - crowd) / sd)
                tick = f"{evt}-T{fl}"
            else:
                p = _cdf((cp + 0.5 - crowd) / sd) - _cdf((fl - 0.5 - crowd) / sd)
                tick = f"{evt}-B{fl + 0.5}"
            bid = max(0.01, min(0.97, round(p - 0.015, 2)))
            ask = max(bid + 0.01, min(0.99, round(p + 0.015, 2)))
            m = {
                "ticker": tick, "event_ticker": evt, "market_type": "binary",
                "yes_sub_title": label, "no_sub_title": label,
                "strike_type": st, "floor_strike": fl, "cap_strike": cp,
                "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
                "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}",
                "yes_bid_size_fp": f"{rnd.choice([12, 40, 85, 150, 300]):.2f}",
                "yes_ask_size_fp": f"{rnd.choice([8, 35, 60, 120, 250]):.2f}",
                "volume_fp": f"{rnd.randint(200, 9000):.2f}",
                "status": "active", "result": "", "expiration_value": "",
                "close_time": f"{d.isoformat()}T23:59:00Z",
                "rules_primary": (f"If the highest temperature recorded at {self.cities[series]['station_name']} "
                                  f"for {d.isoformat()} as reported by the National Weather Service's "
                                  f"Climatological Report (Daily), is {label}, then the market resolves to Yes."),
            }
            if settled:
                from .model import yes_wins
                m["status"] = "finalized"
                m["result"] = "yes" if yes_wins(actual, st, fl, cp) else "no"
                m["expiration_value"] = str(actual)
            out.append(m)
        return out

    # ---------- sports and combos ----------
    def _game_day(self):
        return (self.now - timedelta(hours=5)).date()

    def _game_events(self, series, days, settled_before=None):
        out = []
        for d in days:
            for g in GAMES:
                if g[0] != series:
                    continue
                s_, a, h, al, hl, af, hf, p_home, lean = g
                evt = f"{series}-{d.year % 100:02d}{MONTH_NAMES[d.month]}{d.day:02d}{a}{h}"
                settled = settled_before is not None and d < settled_before
                home_won = random.Random(_seed("game", evt)).random() < p_home
                for code, label, p in ((a, al, 1 - p_home - lean), (h, hl, p_home + lean)):
                    bid, ask = round(p - 0.01, 2), round(p + 0.01, 2)
                    m = {"ticker": f"{evt}-{code}", "event_ticker": evt, "market_type": "binary",
                         "yes_sub_title": label, "no_sub_title": label,
                         "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
                         "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}",
                         "yes_bid_size_fp": "400.00", "yes_ask_size_fp": "350.00", "volume_fp": "25000.00",
                         "status": "active", "result": "", "expiration_value": "",
                         "close_time": f"{(d + timedelta(days=14)).isoformat()}T00:00:00Z",
                         "expected_expiration_time": f"{(d + timedelta(days=1)).isoformat()}T04:00:00Z",
                         "rules_primary": f"If {label} wins the game, the market resolves to Yes."}
                    if settled:
                        won = (code == h) == home_won
                        m.update(status="finalized", result="yes" if won else "no")
                    out.append(m)
        return out

    def _odds(self, path, bookmakers=None):
        sport = path.rstrip("/").split("/")[-2]
        series = ODDS_SPORT.get(sport)
        d = self._game_day() + timedelta(days=1)
        out = []
        for g in GAMES:
            if g[0] != series:
                continue
            s_, a, h, al, hl, af, hf, p_home, lean = g
            books = []
            keys = tuple(bookmakers.split(",")) if bookmakers else ("draftkings", "fanduel", "betmgm", "caesars")
            for i, key in enumerate(keys):
                wob = random.Random(_seed("book", key, h)).uniform(-0.01, 0.01)
                ph, pa = p_home + wob + 0.0225, 1 - p_home - wob + 0.0225
                books.append({"key": key, "title": key, "markets": [{"key": "h2h", "outcomes": [
                    {"name": hf, "price": round(1 / ph, 3)}, {"name": af, "price": round(1 / pa, 3)}]}]})
            out.append({"id": f"demo{a}{h}", "sport_key": sport,
                        "commence_time": f"{(d + timedelta(days=1)).isoformat()}T00:20:00Z",
                        "home_team": hf, "away_team": af, "bookmakers": books})
        return out

    def _prop_markets(self, event_ticker):
        """A short ladder (line - 5, line, line + 5) for each made-up player in that game."""
        series, suf = event_ticker.split("-", 1)
        out = []
        for gs, home, ks, stat, name, line, p, lean in PROPS:
            if ks != series or not suf.endswith(home):
                continue
            step = {"points": 5, "rebounds": 2, "passing_yards": 25}[stat]
            pid = home + name.split()[-1].upper().replace(".", "")
            for k, floor in enumerate((line - step, line, line + step)):
                q = p if floor == line else (p + 0.2 if floor < line else p - 0.2)
                q = min(0.95, max(0.05, q + lean))
                bid, ask = round(q - 0.01, 2), round(q + 0.01, 2)
                n = int(floor + 0.5)
                out.append({"ticker": f"{event_ticker}-{pid}-{n}", "event_ticker": event_ticker,
                            "market_type": "binary", "title": f"{name}: {n}+ {PROP_WORDS[stat]}",
                            "yes_sub_title": f"{name}: {n}+", "strike_type": "greater",
                            "floor_strike": floor,
                            "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
                            "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}",
                            "yes_bid_size_fp": "150.00", "yes_ask_size_fp": "120.00", "volume_fp": "3000.00",
                            "status": "active", "result": "", "expiration_value": "",
                            "close_time": f"{(self._game_day() + timedelta(days=14)).isoformat()}T00:00:00Z",
                            "expected_expiration_time":
                                f"{(self._game_day() + timedelta(days=2)).isoformat()}T04:00:00Z"})
        for gs, home, ks, stat, name, q in BENCH:
            if ks != series or not suf.endswith(home):
                continue
            bid, ask = round(q - 0.01, 2), round(q + 0.01, 2)
            pid = home + name.split()[-1].upper()
            out.append({"ticker": f"{event_ticker}-{pid}-2", "event_ticker": event_ticker,
                        "market_type": "binary", "title": f"{name}: 2+ {PROP_WORDS[stat]}",
                        "yes_sub_title": f"{name}: 2+", "strike_type": "greater", "floor_strike": 1.5,
                        "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
                        "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}",
                        "yes_bid_size_fp": "150.00", "yes_ask_size_fp": "120.00", "volume_fp": "900.00",
                        "status": "active", "result": "", "expiration_value": "",
                        "close_time": f"{(self._game_day() + timedelta(days=14)).isoformat()}T00:00:00Z",
                        "expected_expiration_time":
                            f"{(self._game_day() + timedelta(days=2)).isoformat()}T04:00:00Z"})
        return out

    def _sgo(self, params, headers):
        """SportsGameOdds /v2/events: one event per game, odds keyed by oddID."""
        if not headers.get("x-api-key"):
            raise HttpError("sportsgameodds", 401, "demo: no key")
        series = SGO_LEAGUE.get(params.get("leagueID"))
        start = f"{(self._game_day() + timedelta(days=2)).isoformat()}T00:20:00Z"
        data = []
        for g in GAMES:
            if g[0] != series:
                continue
            odds, players = {}, {}
            for gs, home, ks, stat, name, line, p, lean in PROPS:
                if gs != series or home != g[2]:
                    continue
                pid = name.upper().replace(" ", "_").replace(".", "") + "_1_" + params["leagueID"]
                players[pid] = {"playerID": pid, "name": name}
                over, under = {}, {}
                for book in ("draftkings", "fanduel", "betmgm"):
                    wob = random.Random(_seed("prop", book, name)).uniform(-0.01, 0.01)
                    po, pu = p + wob + 0.025, 1 - p - wob + 0.025
                    am = lambda x: f"{-round(100 * x / (1 - x))}" if x >= 0.5 else f"+{round(100 * (1 - x) / x)}"
                    over[book] = {"odds": am(po), "overUnder": str(line), "available": True}
                    under[book] = {"odds": am(pu), "overUnder": str(line), "available": True}
                base = f"{stat}-{pid}-game-ou"
                for side, by, other in (("over", over, "under"), ("under", under, "over")):
                    odds[f"{base}-{side}"] = {
                        "oddID": f"{base}-{side}", "opposingOddID": f"{base}-{other}",
                        "statID": stat, "statEntityID": pid, "playerID": pid, "periodID": "game",
                        "betTypeID": "ou", "sideID": side, "fairOverUnder": str(line),
                        "fairOdds": "-110", "byBookmaker": by}
            data.append({"eventID": f"demo{g[1]}{g[2]}", "leagueID": params.get("leagueID"),
                         "status": {"startsAt": start}, "players": players, "odds": odds})
        return {"success": True, "data": data, "nextCursor": None}

    def _all_sports_markets(self):
        t = self._game_day()
        ms = []
        for series in {g[0] for g in GAMES}:
            ms += self._game_events(series, (t - timedelta(days=1), t + timedelta(days=1)), settled_before=t)
        return {m["ticker"]: m for m in ms}

    def _combos(self):
        """Three made-up combos: one fairly priced, one cheap, one from a single game."""
        sm = self._all_sports_markets()
        d = self._game_day() + timedelta(days=1)
        tag = f"{d.year % 100:02d}{MONTH_NAMES[d.month]}{d.day:02d}"
        open_ = {t: m for t, m in sm.items() if m["status"] == "active"}

        def leg(t, side="yes"):
            return {"event_ticker": open_[t]["event_ticker"], "market_ticker": t, "side": side}

        nfl = sorted(t for t in open_ if t.startswith("KXNFLGAME"))
        nba = sorted(t for t in open_ if t.startswith("KXNBAGAME"))
        specs = [("A", [nfl[-1], nba[-1]], 1.30), ("B", [nfl[-1], nba[-1]], 0.6),
                 ("C", [nfl[0], nfl[1]], 1.20)]
        out = []
        for name, legs, mult in specs:
            p = 1.0
            for t in legs:
                m = open_[t]
                p *= (float(m["yes_bid_dollars"]) + float(m["yes_ask_dollars"])) / 2
            ask = min(0.97, round(p * mult, 2))
            bid = max(0.01, round(ask - 0.02, 2))
            evt = f"KXMVEDEMOSPORTS-{tag}{name}"
            out.append({"ticker": f"{evt}-1", "event_ticker": evt, "market_type": "binary",
                        "yes_sub_title": "combo", "mve_collection_ticker": "KXMVEDEMOSPORTS",
                        "mve_selected_legs": [leg(t) for t in legs],
                        "yes_bid_dollars": f"{bid:.4f}", "yes_ask_dollars": f"{ask:.4f}",
                        "no_bid_dollars": f"{1 - ask:.4f}", "no_ask_dollars": f"{1 - bid:.4f}",
                        "yes_bid_size_fp": "60.00", "yes_ask_size_fp": "80.00", "volume_fp": "900.00",
                        "status": "active", "result": "", "expiration_value": "",
                        "expected_expiration_time": f"{(d + timedelta(days=1)).isoformat()}T04:00:00Z",
                        "close_time": f"{(d + timedelta(days=14)).isoformat()}T00:00:00Z"})
        return {m["ticker"]: m for m in out}

    def _kalshi(self, path, params):
        if path.endswith("/markets/orderbooks"):
            return {"orderbooks": []}
        if "/series/" in path:
            s = path.rsplit("/", 1)[1]
            if any(g[0] == s for g in GAMES):
                return {"series": {"ticker": s, "category": "Sports", "title": s}}
            if s in self.cities:
                return {"series": {"ticker": s, "category": "Climate and Weather", "title": s}}
            raise HttpError(path, 404, "demo: no such series")
        if path.endswith("/events/multivariate"):
            combos = self._combos()
            return {"events": [{"event_ticker": m["event_ticker"], "series_ticker": "KXMVEDEMOSPORTS",
                                "markets": [m]} for m in combos.values()], "cursor": ""}
        if path.endswith("/markets") and params.get("mve_filter") == "only":
            return {"markets": [m for m in self._combos().values() if m["status"] == "active"], "cursor": ""}
        if path.endswith("/markets") and params.get("tickers"):
            pool = dict(self._all_sports_markets(), **self._combos())
            want = str(params["tickers"]).split(",")
            return {"markets": [pool[t] for t in want if t in pool], "cursor": ""}
        if "/markets/" in path and (path.rsplit("/", 1)[1].startswith("KXMVE") or
                                    any(path.rsplit("/", 1)[1].startswith(g[0]) for g in GAMES)):
            pool = dict(self._all_sports_markets(), **self._combos())
            t = path.rsplit("/", 1)[1]
            if t in pool:
                return {"market": pool[t]}
            raise HttpError(path, 404, "demo: no such market")
        if path.endswith("/markets") and any(params.get("series_ticker") == g[0] for g in GAMES):
            t = self._game_day()
            ms = self._game_events(params["series_ticker"], (t - timedelta(days=1), t + timedelta(days=1)),
                                   settled_before=t)
            return {"markets": [m for m in ms if m["status"] == "active"], "cursor": ""}
        if path.endswith("/markets") and str(params.get("event_ticker", "")).split("-")[0] in {x[2] for x in PROPS + BENCH}:
            return {"markets": self._prop_markets(params["event_ticker"]), "cursor": ""}
        if path.endswith("/markets") and str(params.get("event_ticker", "")).split("-")[0] in (
                "KXNBAPTS", "KXNBAREB", "KXNBA3PT", "KXNFLRSHYDS", "KXNFLRECYDS", "KXNFLREC"):
            return {"markets": [], "cursor": ""}
        if path.endswith("/markets") and str(params.get("event_ticker", "")).startswith(("KXNFL", "KXNBA", "KXMVE")):
            pool = dict(self._all_sports_markets(), **self._combos())
            return {"markets": [m for m in pool.values() if m["event_ticker"] == params["event_ticker"]],
                    "cursor": ""}
        if "/markets/" in path and not path.endswith("/markets/orderbooks"):
            ticker = path.rsplit("/", 1)[1]
            evt = "-".join(ticker.split("-")[:2])
            s, d = evt.split("-")[0], event_date(evt)
            if s in self.cities and d:
                for m in self._event_markets(s, d, d < self._today(s)):
                    if m["ticker"] == ticker:
                        return {"market": m}
            raise HttpError(path, 404, "demo: no such market")
        if path.endswith("/markets"):
            if params.get("series_ticker"):
                s = params["series_ticker"]
                if s not in self.cities:
                    return {"markets": [], "cursor": ""}
                t = self._today(s)
                ms = []
                for d in (t, t + timedelta(days=1)):
                    ms += self._event_markets(s, d, settled=False)
                return {"markets": ms, "cursor": ""}
            if params.get("event_ticker"):
                evt = params["event_ticker"]
                s = evt.split("-")[0]
                d = event_date(evt)
                settled = d is not None and d < self._today(s)
                return {"markets": self._event_markets(s, d, settled), "cursor": ""}
        raise HttpError(path, 404, "demo: unknown Kalshi path")

    # ---------- Open-Meteo ----------
    def _kickoff_weather(self, params):
        """Hourly stadium weather for NFL games: a calm, dry 45°F."""
        start = datetime.combine(self._game_day() - timedelta(days=1), datetime.min.time(), timezone.utc)
        times = [int((start + timedelta(hours=h)).timestamp()) for h in range(24 * 5)]
        n = len(times)
        return {"hourly": {"time": times, "temperature_2m": [45.0] * n, "wind_speed_10m": [6.0] * n,
                           "precipitation": [0.0] * n, "snowfall": [0.0] * n}}

    # ---------- Open-Meteo ----------
    def _openmeteo(self, params):
        model = params.get("models")
        if model in self.reject_models:
            raise HttpError("open-meteo", 400, f'{{"error":true,"reason":"Invalid model {model}"}}')
        lat, lon = float(params["latitude"]), float(params["longitude"])
        series = min(self.cities.values(),
                     key=lambda c: (c["lat"] - lat) ** 2 + (c["lon"] - lon) ** 2)["series"]
        off = self._offset(series)
        n = {"g": 31, "e": 51, "i": 40}.get(model[0], 30)
        model_bias = {"g": 0.6, "e": -0.2, "i": 0.3}.get(model[0], 0)
        tz = timezone(timedelta(hours=off))
        start_local = datetime.combine(self._today(series) - timedelta(days=1), datetime.min.time(), tz)
        hours = [start_local + timedelta(hours=h) for h in range(24 * 4)]
        hourly = {"time": [int(h.timestamp()) for h in hours]}
        for k in range(n + 1):
            name = "temperature_2m" if k == 0 else f"temperature_2m_member{k:02d}"
            rnd = random.Random(_seed("mem", series, model, k))
            vals = []
            for h in hours:
                center = self._center(series, h.date())
                # each member is a whole day's guess: peak near 3 PM, about 12°F cooler at night
                miss = random.Random(_seed("m", series, model, k, h.date())).gauss(model_bias, 1.6)
                diurnal = math.cos((h.hour - 15) / 24 * 2 * math.pi)
                vals.append(round(center + miss - 6 + 6 * diurnal + rnd.uniform(-0.3, 0.3), 1))
            hourly[name] = vals
        return {"latitude": lat, "longitude": lon, "hourly_units": {"temperature_2m": "°F"},
                "hourly": hourly}

    # ---------- NWS ----------
    def _nws(self, url, path, params):
        if "/points/" in path:
            lat, lon = path.split("/points/")[1].split(",")
            return {"properties": {"forecast": f"https://api.weather.gov/gridpoints/DEMO/{lat},{lon}/forecast",
                                   "forecastHourly": f"https://api.weather.gov/gridpoints/DEMO/{lat},{lon}/forecast/hourly"}}
        if path.endswith("/forecast/hourly"):
            lat, lon = (float(x) for x in path.split("/")[-3].split(","))
            series = min(self.cities.values(),
                         key=lambda c: (c["lat"] - lat) ** 2 + (c["lon"] - lon) ** 2)["series"]
            tz = timezone(timedelta(hours=self._offset(series)))
            start = self.now.astimezone(tz).replace(minute=0, second=0, microsecond=0)
            periods = []
            for i in range(48):
                t = start + timedelta(hours=i)
                f = self._center(series, t.date()) - 6 + 6 * math.cos((t.hour - 15) / 24 * 2 * math.pi) + 0.3
                periods.append({"startTime": t.isoformat(), "temperature": round(f), "temperatureUnit": "F"})
            return {"properties": {"periods": periods}}
        if path.endswith("/forecast"):
            lat, lon = (float(x) for x in path.split("/")[-2].split(","))
            series = min(self.cities.values(),
                         key=lambda c: (c["lat"] - lat) ** 2 + (c["lon"] - lon) ** 2)["series"]
            t = self._today(series)
            periods = []
            for i in range(3):
                d = t + timedelta(days=i)
                periods.append({"isDaytime": True, "startTime": f"{d.isoformat()}T06:00:00-05:00",
                                "temperature": round(self._center(series, d) + 0.5), "temperatureUnit": "F"})
            return {"properties": {"periods": periods}}
        if "/stations/" in path and path.endswith("/observations"):
            station = path.split("/stations/")[1].split("/")[0]
            c = self.by_station[station]
            series, off = c["series"], c["utc_offset_standard"]
            tz = timezone(timedelta(hours=off))
            local_now = self.now.astimezone(tz)
            day = local_now.date()
            center = self._center(series, day)
            feats = []
            for hr in range(0, local_now.hour + 1):
                t = datetime.combine(day, datetime.min.time(), tz) + timedelta(hours=hr, minutes=51)
                if t > local_now:
                    break
                f = center - 6 + 6 * math.cos((hr - 15) / 24 * 2 * math.pi) - 0.8
                raw = f"{station} {t.astimezone(timezone.utc):%d%H%M}Z 27008KT 10SM CLR RMK AO2"
                if hr % 6 == 0 and hr:
                    # Every 6 hours the report's remarks carry the 6-hour maximum, which the
                    # continuous readings put a little above the hourly ones.
                    top = max(center - 6 + 6 * math.cos((h - 15) / 24 * 2 * math.pi) - 0.8
                              for h in range(hr - 6, hr + 1)) + 0.4
                    c10 = round((top - 32) * 5 / 9 * 10)
                    raw += f" 1{'1' if c10 < 0 else '0'}{abs(c10):03d}"
                feats.append({"properties": {
                    "timestamp": t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
                    "rawMessage": raw,
                    "temperature": {"unitCode": "wmoUnit:degC", "value": round((f - 32) * 5 / 9, 1)}}})
            return {"features": feats}
        raise HttpError(url, 404, "demo: unknown NWS path")


def demo_injury_pdf(d):
    """A one-page PDF shaped like the NBA's official injury report."""
    text = (f"Injury Report: {d.strftime('%m/%d/%y')} 05:00 PM Page 1 of 1 Game Date Game Time Matchup Team "
            f"Player Name Current Status Reason {d.strftime('%m/%d/%Y')} 07:30 (ET) ATL@NYK New York Knicks "
            "Cross, Jalen Out Injury/Illness - Left Ankle Sprain Boston Celtics Rivera Jr., Tomas "
            "Questionable Injury/Illness - Right Knee Soreness")
    stream = f"BT /F1 6 Tf 20 700 Td ({text}) Tj ET".encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
            b"<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"\nendstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj".encode() + o + b"endobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def demo_bets_csv(db):
    """A few made-up bets in bets.csv format, built from the demo's own
    markets: two that follow practice picks, one of your own calls, one sold
    early and one still open, so the "Your bets" section has something to show."""
    from .model import label_range

    def rng(label):
        r = label_range(label)
        if not r:
            return label
        lo, hi = r
        return f"{lo}-{hi}" if lo is not None and hi is not None else (
            f"{lo} or above" if lo is not None else f"{hi} or below")

    def short(d):
        y, m, dd = d.split("-")
        return f"{int(m)}/{int(dd)}"

    rows = ["day,city,range,side,price,contracts,fees,sold_price,ticker,note"]
    settled = (db.q("""SELECT * FROM picks WHERE result='won' AND category='weather'
                       ORDER BY market_date LIMIT 1""")
               + db.q("""SELECT * FROM picks WHERE result='lost' AND category='weather'
                         ORDER BY market_date LIMIT 1"""))
    for i, p in enumerate(settled):
        fees = "0" if i == 1 else ""
        note = "limit order, no fee" if i == 1 else "followed the app"
        rows.append(f"{short(p['market_date'])},{p['city']},{rng(p['label'])},{p['side']},"
                    f"{round(p['price'] * 100)},{10 if i == 0 else 5},{fees},,,{note}")
    own = db.q("""SELECT e.* FROM evaluations e JOIN settlements s ON s.ticker=e.ticker
                  LEFT JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                  WHERE p.id IS NULL AND e.side='yes' AND e.category='weather' AND e.price BETWEEN 0.15 AND 0.6
                  ORDER BY e.market_date, e.price DESC LIMIT 1""")
    for e in own:
        rows.append(f"{short(e['market_date'])},{e['city']},{rng(e['label'])},yes,"
                    f"{round(e['price'] * 100)},8,,,,my own hunch")
    open_picks = db.q("""SELECT p.* FROM picks p LEFT JOIN settlements s ON s.ticker=p.ticker
                         WHERE s.ticker IS NULL AND p.category='weather'
                         ORDER BY p.market_date, p.ev_cents DESC LIMIT 2""")
    for i, p in enumerate(open_picks):
        sold = f"{min(95, round(p['price'] * 100) + 9)}" if i == 0 else ""
        note = "sold early" if i == 0 else ""
        rows.append(f"{short(p['market_date'])},{p['city']},{rng(p['label'])},{p['side']},"
                    f"{round(p['price'] * 100)},6,,{sold},,{note}")
    # One bet on a game that has finished, and one combo still open.
    game = db.q("""SELECT ticker, yes_ask FROM market_snapshots WHERE category='sports'
                   AND market_date < (SELECT MAX(market_date) FROM market_snapshots WHERE category='sports')
                   ORDER BY ticker LIMIT 1""")
    for g in game:
        rows.append(f",,,yes,{round(g['yes_ask'] * 100)},12,,,{g['ticker']},game bet")
    combo = db.q("SELECT ticker, yes_ask FROM combo_checks WHERE same_game=1 ORDER BY run_id DESC LIMIT 1")
    for c in combo:
        rows.append(f",,,yes,{round(c['yes_ask'] * 100)},20,,,{c['ticker']},my parlay")
    return "\n".join(rows) + "\n"
