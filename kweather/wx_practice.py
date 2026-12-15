"""Practice only (Dec 14, on her yes): new weather sources, tracked next to Kalshi's prices.

The Dec 14 study found that the app's own forecast is already corrected for each city's
recent miss, and weather still loses money, so a better forecast alone isn't the answer.
These tests ask whether a different source spots mispriced brackets that the app misses:

* nbm: the National Weather Service's blend (NBM) gives a forecast range for each station's
  high (its NBP bulletin: a middle value and a spread). The app turns that range into a
  chance for each Kalshi bracket. NWS keeps the bulletin only 2 days, so it can't be tested
  on the past; it has to be saved from now on.
* polymarket: Polymarket runs "highest temperature in NYC on ..." markets with the same
  brackets for some cities. Its price for each bracket is saved next to Kalshi's. Its past
  prices are gone, so this too can only be tested going forward.
* More cities: Phoenix and Dallas (config `extra_cities`) are tracked with the NBM chance,
  since the app's own forecast covers only her 5 cities. Their weather station comes from
  Kalshi's own settlement rules for the series.

At each hour in `record_hours` (Eastern), the first run of the day after that hour saves,
for every bracket of that day's high in each city: the source's chance, and Kalshi's Yes and
No ask. Once Kalshi settles, the result is saved too. The Record tab then grades a practice
pick wherever the source's chance beats Kalshi's ask by `min_edge_cents` after the fee
(1 share, the better side), and also "buy Kalshi's favorite" at each hour, so the timing
question (8 AM or noon) gets answered from the same rows.

Nothing here places an order, goes on Bet now or changes a pick: the app stays read-only.
"""
import math
import re
from datetime import datetime, timedelta, timezone

from .fees import fee_per_contract
from .model import strike_range
from .sports import EASTERN

SCHEMA = """CREATE TABLE IF NOT EXISTS wx_practice (
  source TEXT, hour INTEGER, city TEXT, day TEXT, ticker TEXT, lo INTEGER, hi INTEGER,
  chance REAL, yes_ask REAL, no_ask REAL, recorded_at TEXT, result TEXT,
  PRIMARY KEY (source, hour, ticker))"""
NBM_SCHEMA = """CREATE TABLE IF NOT EXISTS wx_nbm (
  station TEXT, day TEXT, issued TEXT, mean REAL, sd REAL, p10 REAL, p25 REAL, p50 REAL, p75 REAL,
  p90 REAL, saved_at TEXT, PRIMARY KEY (station, day))"""
STATION_SCHEMA = "CREATE TABLE IF NOT EXISTS wx_stations (series TEXT PRIMARY KEY, station TEXT, checked_at TEXT)"

NBM_ROOT = "https://nomads.ncep.noaa.gov/pub/data/nccf/com/blend/prod"
GAMMA = "https://gamma-api.polymarket.com"
MONTHS = "january february march april may june july august september october november december".split()


def settings(cfg):
    return ((cfg.get("picks") or {}).get("weather_sources_practice")) or {}


def setup(db):
    for s in (SCHEMA, NBM_SCHEMA, STATION_SCHEMA):
        db.x(s)


# ---------------------------------------------------------------- NBM bulletin
def _vals(line):
    """'     TXNMN  63  46| 47  37' -> ('TXNMN', [63, 46, 47, 37])."""
    toks = line.replace("|", " ").split()
    if not toks:
        return None, []
    out = []
    for t in toks[1:]:
        try:
            out.append(float(t))
        except ValueError:
            out.append(None)
    return toks[0], out


def parse_nbp_block(lines, day):
    """One station's NBP block -> the high for local day `day` (a date): {mean, sd, p10..p90},
    or None. The daytime high sits in the column valid at 00 UTC the next day."""
    if not lines:
        return None
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})\s+(\d{2})(\d{2})\s*UTC", lines[0])
    if not m:
        return None
    issued = datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)), int(m.group(4)), tzinfo=timezone.utc)
    rows = {}
    for ln in lines[1:]:
        k, v = _vals(ln)
        if k:
            rows.setdefault(k, v)
    fhr = rows.get("FHR") or []
    target = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1)
    idx = None
    for i, h in enumerate(fhr):
        if h is not None and issued + timedelta(hours=h) == target:
            idx = i
            break
    if idx is None:
        return None

    def at(key):
        v = rows.get(key) or []
        return v[idx] if idx < len(v) else None

    mean, sd = at("TXNMN"), at("TXNSD")
    if mean is None:
        return None
    return {"issued": issued.isoformat(), "mean": mean, "sd": sd, "p10": at("TXNP1"), "p25": at("TXNP2"),
            "p50": at("TXNP5"), "p75": at("TXNP7"), "p90": at("TXNP9")}


def read_nbp(session, stations, now, timeout=120):
    """{station: [lines of its block]} from the newest NBP bulletin, read line by line so the
    ~35 MB file never sits in memory whole. Returns ({}, None) when none is posted."""
    want = set(stations)
    for back in (0, 1):
        d = (now - timedelta(days=back)).strftime("%Y%m%d")
        for hh in ("19", "13", "07", "01"):
            url = f"{NBM_ROOT}/blend.{d}/{hh}/text/blend_nbptx.t{hh}z"
            try:
                r = session.get(url, timeout=timeout, stream=True, headers={"Accept": "*/*"})
            except Exception:
                continue
            if r.status_code != 200:
                r.close()
                continue
            out, cur = {}, None
            try:
                for raw in r.iter_lines():
                    ln = raw.decode("ascii", "replace") if isinstance(raw, bytes) else (raw or "")
                    head = ln.split()[0] if ln.strip() else ""
                    if head in want and "NBP GUIDANCE" in ln:
                        cur = head
                        out[cur] = [ln]
                        continue
                    if cur:
                        if not ln.strip() or "NBP GUIDANCE" in ln:
                            cur = None
                        else:
                            out[cur].append(ln)
                    if len(out) == len(want) and cur is None:
                        break
            finally:
                r.close()
            if out:
                return out, url
    return {}, None


def normal_chance(mean, sd, lo, hi):
    """Chance the whole-degree high lands in [lo, hi] (None = open end) under a normal curve."""
    sd = max(1.0, float(sd or 0) or 1.0)

    def cdf(x):
        return 0.5 * (1 + math.erf((x - mean) / (sd * math.sqrt(2))))

    a = 0.0 if lo is None else cdf(lo - 0.5)
    b = 1.0 if hi is None else cdf(hi + 0.5)
    return max(0.0, min(1.0, b - a))


# ---------------------------------------------------------------- Polymarket
def poly_range(title):
    """'62-63°F' -> (62, 63); '61°F or below' -> (None, 61); '72°F or higher' -> (72, None)."""
    t = (title or "").lower()
    nums = [int(x) for x in re.findall(r"\d+", t)]  # "62-63" is a range, not a minus
    if not nums:
        return None
    if "below" in t or "lower" in t or "less" in t:
        return (None, nums[0])
    if "higher" in t or "above" in t or "more" in t:
        return (nums[0], None)
    if len(nums) >= 2:
        return (nums[0], nums[1])
    return (nums[0], nums[0])


def poly_slug(city_slug, day):
    return f"highest-temperature-in-{city_slug}-on-{MONTHS[day.month - 1]}-{day.day}-{day.year}"


def poly_prices(http, city_slug, day, max_spread):
    """{(lo, hi): mid price} for one city's day, from brackets someone is both buying and selling."""
    try:
        evs = http.get_json(GAMMA + "/events", params={"slug": poly_slug(city_slug, day)}) or []
    except Exception:
        return {}
    ev = evs[0] if isinstance(evs, list) and evs else (evs if isinstance(evs, dict) else {})
    out = {}
    for mk in ev.get("markets") or []:
        rng = poly_range(mk.get("groupItemTitle") or mk.get("question") or "")
        try:
            bid, ask = float(mk.get("bestBid")), float(mk.get("bestAsk"))
        except (TypeError, ValueError):
            continue
        if rng and 0 < bid <= ask < 1 and ask - bid <= max_spread:
            out[rng] = round((bid + ask) / 2, 4)
    return out


# ---------------------------------------------------------------- stations for extra cities
def series_station(up, series):
    """'KXHIGHTDAL' -> 'KDFW', from the NWS climate report Kalshi names in its rules. Saved."""
    r = up.db.q("SELECT station FROM wx_stations WHERE series=?", (series,))
    if r and r[0]["station"]:
        return r[0]["station"]
    st = None
    try:
        s = up.kalshi.series(series)
        for src in s.get("settlement_sources") or []:
            m = re.search(r"issuedby=([A-Za-z]{3})", src.get("url") or "")
            if m:
                st = "K" + m.group(1).upper()
                break
    except Exception:
        st = None
    if st:
        up.db.x("INSERT OR REPLACE INTO wx_stations VALUES (?,?,?)", (series, st, up.now_iso))
    return st


# ---------------------------------------------------------------- recording
def _cities(up):
    """[(name, series, station, utc_offset, polymarket slug or None)] for every tracked city."""
    st = settings(up.cfg)
    slugs = {k.lower(): v for k, v in (st.get("polymarket_slugs") or {}).items()}
    out = []
    for c in up.cfg.get("cities") or []:
        if c.get("enabled", True) and c.get("series") and c.get("station"):
            out.append((c["name"], c["series"].upper(), c["station"], c.get("utc_offset_standard", -5),
                        slugs.get(c["name"].lower())))
    for c in st.get("extra_cities") or []:
        station = c.get("station") or series_station(up, c["series"].upper())
        if station:
            out.append((c["name"], c["series"].upper(), station, c.get("utc_offset_standard", -6),
                        slugs.get(c["name"].lower())))
    return out


def _due_hours(db, st, now):
    """The record hours that have passed today (Eastern) and have no rows yet."""
    et = now.astimezone(EASTERN)
    today = et.date().isoformat()
    due = []
    for h in st.get("record_hours") or [8, 12]:
        h = int(h)
        if et.hour < h or et.hour >= h + 4:
            continue  # a run more than 4 hours late doesn't count as that hour
        if not db.q("SELECT 1 FROM wx_practice WHERE hour=? AND day=? LIMIT 1", (h, today)):
            due.append(h)
    return due


def record(up):
    """Saves this hour's rows if due, then fills in results. Returns {saved, graded}."""
    st = settings(up.cfg)
    if not st.get("enabled"):
        return {}
    setup(up.db)
    out = {"saved": 0, "graded": grade(up)}
    due = _due_hours(up.db, st, up.now)
    if not due:
        return out
    hour = due[-1]
    cities = _cities(up)
    if not cities:
        return out
    sess = getattr(up.http, "session", None)  # the demo's stand-in has none
    nbm_blocks, _ = read_nbp(sess, [c[2] for c in cities], up.now) if sess else ({}, None)
    for name, series, station, off, slug in cities:
        day = (up.now + timedelta(hours=off)).date()
        try:
            ms = up.kalshi.open_markets(series)
        except Exception:
            continue
        from .sources.kalshi import parse_market
        ms = [parse_market(m) for m in ms]
        ms = [m for m in ms if m["market_date"] == day and m["yes_ask"] is not None and m["no_ask"] is not None]
        if not ms:
            continue
        nb = parse_nbp_block(nbm_blocks.get(station), day)
        if nb:
            up.db.x("INSERT OR REPLACE INTO wx_nbm VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (station, day.isoformat(), nb["issued"], nb["mean"], nb["sd"], nb["p10"], nb["p25"],
                     nb["p50"], nb["p75"], nb["p90"], up.now_iso))
        poly = poly_prices(up.http, slug, day, float(st.get("poly_max_spread", 0.1))) if slug else {}
        for m in ms:
            try:
                rng = strike_range(m["strike_type"], m["floor"], m["cap"])
            except TypeError:
                rng = None
            if not rng:
                continue
            for source, chance in (("nbm", normal_chance(nb["mean"], nb["sd"], *rng) if nb else None),
                                   ("polymarket", poly.get(rng))):
                if chance is None:
                    continue
                up.db.x("INSERT OR IGNORE INTO wx_practice VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)",
                        (source, hour, name, day.isoformat(), m["ticker"], rng[0], rng[1], round(chance, 4),
                         m["yes_ask"], m["no_ask"], up.now_iso))
                out["saved"] += 1
    return out


def grade(up, cap=300):
    """Fills in Kalshi's result for saved brackets whose day is over."""
    rows = up.db.q("""SELECT DISTINCT ticker FROM wx_practice WHERE result IS NULL AND day < ?
                      LIMIT ?""", (up.now.astimezone(EASTERN).date().isoformat(), cap))
    tickers = [r["ticker"] for r in rows]
    if not tickers:
        return 0
    try:
        got = up.kalshi.markets_by_ticker(tickers)
    except Exception:
        return 0
    n = 0
    for t, m in got.items():
        res = (m.get("result") or "").lower()
        if res in ("yes", "no"):
            up.db.x("UPDATE wx_practice SET result=? WHERE ticker=? AND result IS NULL", (res, t))
            n += 1
    return n


# ---------------------------------------------------------------- grading for the page
def pick_of(chance, yes_ask, no_ask, min_edge, rate=0.07):
    """(side, price) where the source beats Kalshi's ask by min_edge after the fee, else None."""
    best = None
    for side, p, price in (("yes", chance, yes_ask), ("no", 1 - chance, no_ask)):
        if price is None or not 0 < price < 1:
            continue
        edge = p - price - fee_per_contract(price, 1, rate)
        if edge >= min_edge and (best is None or edge > best[2]):
            best = (side, price, edge)
    return best[:2] if best else None


def _pnl(side, price, result, rate):
    fee = fee_per_contract(price, 1, rate)
    return (1 - price - fee) if result == side else (-price - fee)


def stats(db, cfg):
    """{groups: {(label, hour): {n, won, pnl}}, waiting, days, first, last}."""
    st = settings(cfg)
    if not st.get("enabled"):
        return {}
    setup(db)
    rate = float((cfg.get("picks") or {}).get("fee_rate", 0.07))
    edge = float(st.get("min_edge_cents", 5)) / 100
    extra = {c["name"] for c in st.get("extra_cities") or []}
    groups, waiting, days = {}, 0, set()
    rows = db.q("SELECT * FROM wx_practice ORDER BY day, hour")
    favs = {}
    for r in rows:
        if r["result"] is None:
            p = pick_of(r["chance"], r["yes_ask"], r["no_ask"], edge, rate)
            waiting += 1 if p else 0
            continue
        days.add(r["day"])
        src = "NWS forecast range" if r["source"] == "nbm" else "Polymarket price"
        if r["source"] == "nbm" and r["city"] in extra:
            src = "NWS range, Phoenix and Dallas"
        p = pick_of(r["chance"], r["yes_ask"], r["no_ask"], edge, rate)
        if p:
            g = groups.setdefault((src, r["hour"]), {"n": 0, "won": 0, "pnl": 0.0})
            g["n"] += 1
            g["won"] += r["result"] == p[0]
            g["pnl"] += _pnl(p[0], p[1], r["result"], rate)
        if r["source"] == "nbm" and r["yes_ask"]:
            key = (r["city"], r["day"], r["hour"])
            if key not in favs or r["yes_ask"] > favs[key]["yes_ask"]:
                favs[key] = r
    # Kalshi's own favorite at that hour, once per city and day (the timing question).
    for (city, _, hour), f in favs.items():
        label = "Kalshi favorite, Phoenix and Dallas" if city in extra else "Kalshi favorite, your 5 cities"
        g = groups.setdefault((label, hour), {"n": 0, "won": 0, "pnl": 0.0})
        g["n"] += 1
        g["won"] += f["result"] == "yes"
        g["pnl"] += _pnl("yes", f["yes_ask"], f["result"], rate)
    ds = sorted(days)
    return {"groups": groups, "waiting": waiting, "days": len(ds), "first": ds[0] if ds else None,
            "last": ds[-1] if ds else None, "saved": len(rows)}
