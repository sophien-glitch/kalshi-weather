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
    "KXHIGHNY": ("New York", 52, -1.0, 40.7789, -73.9692, "KNYC"),
    "KXHIGHCHI": ("Chicago", 41, 0.4, 41.7861, -87.7522, "KMDW"),
    "KXHIGHMIA": ("Miami", 79, 0.0, 25.7881, -80.3169, "KMIA"),
    "KXHIGHAUS": ("Austin", 68, 1.0, 30.1831, -97.6799, "KAUS"),
    "KXHIGHDEN": ("Denver", 50, -1.0, 39.8466, -104.6562, "KDEN"),
}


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
        if "open-meteo" in host:
            return self._openmeteo(params)
        if "weather.gov" in host:
            return self._nws(url, path, params)
        raise HttpError(url, 404, "demo has no data for this address")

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

    def _kalshi(self, path, params):
        if path.endswith("/markets/orderbooks"):
            return {"orderbooks": []}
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
            return {"properties": {"forecast": f"https://api.weather.gov/gridpoints/DEMO/{lat},{lon}/forecast"}}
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
                feats.append({"properties": {
                    "timestamp": t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
                    "temperature": {"unitCode": "wmoUnit:degC", "value": round((f - 32) * 5 / 9, 1)}}})
            return {"features": feats}
        raise HttpError(url, 404, "demo: unknown NWS path")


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
    settled = (db.q("""SELECT * FROM picks WHERE result='won' ORDER BY market_date LIMIT 1""")
               + db.q("""SELECT * FROM picks WHERE result='lost' ORDER BY market_date LIMIT 1"""))
    for i, p in enumerate(settled):
        fees = "0" if i == 1 else ""
        note = "limit order, no fee" if i == 1 else "followed the app"
        rows.append(f"{short(p['market_date'])},{p['city']},{rng(p['label'])},{p['side']},"
                    f"{round(p['price'] * 100)},{10 if i == 0 else 5},{fees},,,{note}")
    own = db.q("""SELECT e.* FROM evaluations e JOIN settlements s ON s.ticker=e.ticker
                  LEFT JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                  WHERE p.id IS NULL AND e.side='yes' AND e.price BETWEEN 0.15 AND 0.6
                  ORDER BY e.market_date, e.price DESC LIMIT 1""")
    for e in own:
        rows.append(f"{short(e['market_date'])},{e['city']},{rng(e['label'])},yes,"
                    f"{round(e['price'] * 100)},8,,,,my own hunch")
    open_picks = db.q("""SELECT p.* FROM picks p LEFT JOIN settlements s ON s.ticker=p.ticker
                         WHERE s.ticker IS NULL ORDER BY p.market_date, p.ev_cents DESC LIMIT 2""")
    for i, p in enumerate(open_picks):
        sold = f"{min(95, round(p['price'] * 100) + 9)}" if i == 0 else ""
        note = "sold early" if i == 0 else ""
        rows.append(f"{short(p['market_date'])},{p['city']},{rng(p['label'])},{p['side']},"
                    f"{round(p['price'] * 100)},6,,{sold},,{note}")
    return "\n".join(rows) + "\n"
