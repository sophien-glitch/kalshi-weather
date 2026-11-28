"""Weather additions, Nov 2026: the things people who trade these markets say
matter more than a better forecast.

1. Official high vs hourly readings. The official high comes from the weather
   station's continuous readings, not the hourly reports, so it usually lands a
   little above the best hourly reading: in one backtest of 204 city-days
   (MiguelTheGamer/kalshi-weather-backtest on GitHub) it was the same 39% of the
   time, 1°F higher 52%, 2°F higher 7%. Each hourly report's remarks also carry
   a 6-hour maximum (a "1sTTT" group, in tenths of °C) from those continuous
   readings, and the official high is never below it.
2. City bias. Each city's forecasts can run warm or cold. The app learns that
   from its own misses over the last 30 days and corrects for it.
3. Rules check. Kalshi's rules name the station and the source a market settles
   on. Two backtests say Kalshi moved daily highs to The Weather Company in
   August 2026, while its help page still says the NWS climate report. The app
   reads the rules every run and warns when they change.
4. Same-day ceiling. From past days, how much higher each city's official high
   ended up than the best reading so far at each hour of the day.

v4 (Nov 28), from a study of the app's own settled weather picks:
5. Readings vs official high, per station. The gap above comes from stations
   that report once an hour. Chicago, Miami, Austin and Denver report about
   every 5 minutes, and there the official high matched the best reading or
   came in 1°F below it (rounding), never 1°F above as the app assumed. Each
   station now learns its own gap from past days, starting from a default for
   its kind.
6. Each city's typical miss. The app assumed day-before forecasts miss by
   about 2.8°F; its own misses ran 1.4-2.0°F. Too wide made cheap long shots
   look better than they were. The day-before width is now learned per city.

All read-only, from data the app already saves.
"""
import hashlib
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

# Official high minus the best hourly reading (rounded), from the backtest above.
# A sliver at -1 and +3 so neither is treated as impossible.
DEFAULT_OFFSETS = {-1: 0.01, 0: 0.39, 1: 0.51, 2: 0.07, 3: 0.02}
# Stations that report about every 5 minutes: the official high is usually the
# best reading itself, sometimes 1°F either side from rounding (Nov 2026 data).
FIVE_MINUTE_OFFSETS = {-2: 0.02, -1: 0.25, 0: 0.5, 1: 0.21, 2: 0.02}
# A day with at least this many readings counts as a 5-minute station.
FIVE_MINUTE_READINGS = 48

SCHEMA = """
CREATE TABLE IF NOT EXISTS obs_max6 (
  station TEXT, obs_time TEXT, max6_f REAL, UNIQUE (station, obs_time)
);
CREATE TABLE IF NOT EXISTS weather_rules (
  series TEXT, text_hash TEXT, source TEXT, station_named INTEGER, first_seen TEXT, last_seen TEXT,
  text TEXT, PRIMARY KEY (series, text_hash)
);
"""


def setup(db):
    for stmt in SCHEMA.strip().split(";"):
        if stmt.strip():
            db.x(stmt)


# ---------- 1. official high vs hourly readings ----------

_RMK = re.compile(r"\bRMK\b(.*)$")
_MAX6 = re.compile(r"(?:^|\s)1([01])(\d{3})(?=\s|$)")


def six_hour_max_f(raw_message):
    """The 6-hour maximum from a METAR's remarks ("10156" = 15.6°C), in °F, or None.
    Only looked for after RMK, where the group lives."""
    m = _RMK.search(raw_message or "")
    if not m:
        return None
    g = _MAX6.search(m.group(1))
    if not g:
        return None
    c = int(g.group(2)) / 10 * (-1 if g.group(1) == "1" else 1)
    return c * 9 / 5 + 32


def official_pmf(hourly_max_f, max6_f=None, offsets=None):
    """{whole degree: chance} for the official high, judged only from what's
    been measured so far: the best hourly reading plus the usual gap, never
    below the 6-hour maximum."""
    if hourly_max_f is None and max6_f is None:
        return {}
    offsets = offsets or DEFAULT_OFFSETS
    base = math.floor((hourly_max_f if hourly_max_f is not None else max6_f) + 0.5)
    pmf = defaultdict(float)
    for off, p in offsets.items():
        pmf[base + int(off)] += float(p)
    if max6_f is not None:
        lo = math.floor(max6_f + 0.5)
        for k in [k for k in pmf if k < lo]:
            pmf[lo] += pmf.pop(k)
    total = sum(pmf.values())
    return {k: v / total for k, v in pmf.items() if v > 0}


def combine_max(past, future):
    """The final high is the warmer of what's already happened and what's still
    to come: P(final <= k) = P(past <= k) x P(future <= k)."""
    if not past:
        return dict(future)
    if not future:
        return dict(past)
    ks = range(min(min(past), min(future)), max(max(past), max(future)) + 1)
    out, prev = {}, 0.0
    cp = cf = 0.0
    for k in ks:
        cp += past.get(k, 0.0)
        cf += future.get(k, 0.0)
        c = cp * cf
        if c - prev > 1e-12:
            out[k] = c - prev
        prev = c
    total = sum(out.values())
    return {k: v / total for k, v in out.items()} if total else dict(past)


def mix(a, b, w):
    """w x a + (1 - w) x b."""
    out = {}
    for k in set(a) | set(b):
        out[k] = w * a.get(k, 0.0) + (1 - w) * b.get(k, 0.0)
    total = sum(out.values())
    return {k: v / total for k, v in out.items() if v > 0} if total else b


# ---------- 2. city bias ----------

def _actual_highs(db):
    """{(city, date): official high} from Kalshi's settled values (exact only)."""
    out = {}
    for r in db.q("""SELECT DISTINCT s.city, s.market_date, t.settled_value FROM settlements t
                     JOIN market_snapshots s ON s.ticker=t.ticker
                     WHERE s.category='weather' AND t.settled_value IS NOT NULL AND t.settled_value != ''"""):
        try:
            out[(r["city"], r["market_date"])] = float(r["settled_value"])
        except (TypeError, ValueError):
            pass
    return out


def forecast_misses(db, city, offset_h, now, days=30, actual=None):
    """[(date, actual - forecast)] for the city's settled days in the window. The
    forecast is the app's middle (before any bias) from the last run before 6 PM
    local the evening before, the moment most day-ahead bets are made."""
    actual = actual if actual is not None else _actual_highs(db)
    start = (now + timedelta(hours=offset_h)).date() - timedelta(days=days)
    out = []
    for (c, md), v in sorted(actual.items()):
        if c != city:
            continue
        d = date.fromisoformat(md)
        if d < start:
            continue
        tz = timezone(timedelta(hours=offset_h))
        cut = datetime(d.year, d.month, d.day, 18, tzinfo=tz) - timedelta(days=1)
        r = db.q("""SELECT anchor_f FROM weather_blend WHERE city=? AND market_date=? AND evaluated_at<=?
                    AND anchor_f IS NOT NULL ORDER BY evaluated_at DESC LIMIT 1""",
                 (city, md, cut.astimezone(timezone.utc).isoformat(timespec="seconds")))
        if r:
            out.append((md, v - r[0]["anchor_f"]))
    return out


def learned_bias(misses, min_days=7, shrink_days=5, cap_f=4.0):
    """How many °F to add to the city's forecasts, or 0 with too few days. The
    average miss is pulled toward 0 when there are few days behind it."""
    n = len(misses)
    if n < min_days:
        return 0.0
    mean = sum(m for _, m in misses) / n
    b = mean * n / (n + shrink_days)
    return max(-cap_f, min(cap_f, b))


def learned_spread(misses, prior_f=2.0, min_days=3, shrink_days=5, floor_f=1.2, cap_f=4.0):
    """How widely the city's day-before forecast misses, in °F (a standard
    deviation), or None with too few days. Pulled toward `prior_f` when there
    are few days, never below `floor_f` (a handful of lucky days shouldn't make
    the app overconfident) or above `cap_f`."""
    xs = [m for _, m in misses]
    n = len(xs)
    if n < min_days:
        return None
    mean = sum(xs) / n
    var = sum((x - mean) ** 2 for x in xs) / n
    sd = math.sqrt((n * var + shrink_days * prior_f ** 2) / (n + shrink_days))
    return max(floor_f, min(cap_f, sd))


# ---------- 3. rules check ----------

def settles_on(text):
    t = (text or "").lower()
    if "weather company" in t:
        return "The Weather Company"
    if "climat" in t or "national weather service" in t or "nws" in t:
        return "NWS climate report"
    return "unknown"


def check_rules(db, city, markets, now_iso, recent_days=3):
    """Saves each version of the city's market rules and returns plain warnings:
    a settlement source other than the NWS climate report, a station the rules
    don't name, or rules that changed in the last few days. Also returns a
    status line for the page."""
    texts = [m.get("rules_primary") for m in markets if m.get("rules_primary")]
    if not texts:
        return [], None
    text = max(set(texts), key=texts.count)
    h = hashlib.sha1(text.encode()).hexdigest()[:16]
    source = settles_on(text)
    names = [city.get("station_name") or "", city.get("rules_code") or "", city.get("station") or ""]
    named = any(n and n.lower() in text.lower() for n in names)
    series = city["series"]
    db.x("""INSERT INTO weather_rules VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(series, text_hash) DO UPDATE SET last_seen=excluded.last_seen""",
         (series, h, source, int(named), now_iso, now_iso, text))
    older = db.q("""SELECT source, first_seen FROM weather_rules WHERE series=? AND text_hash!=?
                    ORDER BY last_seen DESC LIMIT 1""", (series, h))
    first = db.q("SELECT first_seen FROM weather_rules WHERE series=? AND text_hash=?", (series, h))[0]["first_seen"]
    warn = []
    name = city["name"]
    if source == "The Weather Company":
        warn.append(f"{name}: Kalshi's rules say this market settles on The Weather Company, not the NWS "
                    "climate report. The app's forecasts and readings follow NWS, which matched on almost "
                    "every day in one backtest, but not all.")
    elif source == "unknown":
        warn.append(f"{name}: couldn't tell from Kalshi's rules what this market settles on. Read them "
                    "on Kalshi before betting.")
    if not named:
        warn.append(f"{name}: Kalshi's rules don't name {city.get('station_name')}, the station the app "
                    "reads. Check which station the market settles on.")
    try:
        fresh = datetime.fromisoformat(now_iso) - datetime.fromisoformat(first) <= timedelta(days=recent_days)
    except ValueError:
        fresh = False
    if older and fresh:
        was = older[0]["source"]
        change = (f"from the {was} to the {source}" if was != source else "(same source, new wording)")
        warn.append(f"{name}: Kalshi changed this market's rules {change}. Read them before betting.")
    status = {"city": name, "source": source, "station_named": named,
              "changed": bool(older and fresh)}
    return warn, status


# ---------- 4. same-day ceiling ----------

def _local(iso, offset_h):
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timezone(timedelta(hours=offset_h)))


def ceiling_table(db, city, offset_h, now, days=60, hours=range(8, 22), actual=None):
    """{local hour: {gap: share}, plus '_n': {hour: days}} where gap = official high
    minus the best reading before that hour (rounded), from the city's past days."""
    actual = actual if actual is not None else _actual_highs(db)
    start = (now + timedelta(hours=offset_h)).date() - timedelta(days=days)
    days_by = defaultdict(list)
    for r in db.q("SELECT obs_time, temp_f FROM observations WHERE city=?", (city["name"],)):
        t = _local(r["obs_time"], offset_h)
        if t is None or r["temp_f"] is None:
            continue
        days_by[t.date()].append((t, r["temp_f"]))
    counts = {h: defaultdict(int) for h in hours}
    n = defaultdict(int)
    for d, rows in days_by.items():
        v = actual.get((city["name"], d.isoformat()))
        if v is None or d < start:
            continue
        for h in hours:
            before = [x for t, x in rows if t.hour < h]
            if len(before) < max(3, h // 2):
                continue  # too few readings that day to trust
            gap = int(round(v)) - math.floor(max(before) + 0.5)
            counts[h][gap] += 1
            n[h] += 1
    out = {"_n": dict(n)}
    for h in hours:
        if n[h]:
            out[h] = {g: c / n[h] for g, c in counts[h].items()}
    return out


def reading_gaps(db, city, offset_h, now, days=60, actual=None, min_readings=12):
    """({gap: days}, readings per day) where gap = official high minus the day's
    best reading (rounded), over the city's settled days with enough readings."""
    actual = actual if actual is not None else _actual_highs(db)
    start = (now + timedelta(hours=offset_h)).date() - timedelta(days=days)
    days_by = defaultdict(list)
    for r in db.q("SELECT obs_time, temp_f FROM observations WHERE city=?", (city["name"],)):
        t = _local(r["obs_time"], offset_h)
        if t is None or r["temp_f"] is None:
            continue
        days_by[t.date()].append(r["temp_f"])
    gaps, per = defaultdict(int), []
    for d, xs in days_by.items():
        v = actual.get((city["name"], d.isoformat()))
        if v is None or d < start or len(xs) < min_readings:
            continue
        gaps[int(round(v)) - math.floor(max(xs) + 0.5)] += 1
        per.append(len(xs))
    per.sort()
    return dict(gaps), (per[len(per) // 2] if per else None)


def station_offsets(gaps, readings_per_day, hourly=None, five_minute=None, shrink_days=10):
    """(offsets, kind): the station's own gaps, pulled toward the default for its
    kind (hourly or 5-minute) as if the default were `shrink_days` extra days."""
    five = readings_per_day is not None and readings_per_day >= FIVE_MINUTE_READINGS
    base = dict(five_minute or FIVE_MINUTE_OFFSETS) if five else dict(hourly or DEFAULT_OFFSETS)
    n = sum(gaps.values())
    out = {k: shrink_days * v for k, v in base.items()}
    for g, c in gaps.items():
        if abs(g) <= 4:
            out[g] = out.get(g, 0.0) + c
    total = n + shrink_days if n else shrink_days
    total = sum(out.values()) or total
    return {k: v / total for k, v in sorted(out.items()) if v > 0}, ("5-minute" if five else "hourly")


def ceiling_pmf(table, hour, best_reading_f, min_days=15):
    """{whole degree: chance} for the official high from past days at this hour,
    or ({}, 0) with too few days."""
    n = (table.get("_n") or {}).get(hour, 0)
    dist = table.get(hour)
    if not dist or n < min_days or best_reading_f is None:
        return {}, n
    base = math.floor(best_reading_f + 0.5)
    return {base + g: p for g, p in dist.items()}, n
