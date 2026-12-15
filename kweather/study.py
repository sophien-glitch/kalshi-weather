"""Temporary study (Dec 15, branch only, not merged): new data sources for the practice-only
kinds. Reads only public data (Kalshi market prices and trades, Open-Meteo past forecasts,
Iowa State climate reports, the NWS forecast range bulletin, Polymarket), never her account.
Prints practice results at 1 share after Kalshi's fee."""
import math
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests

from .config import user_agent
from .http import Http
from .sources.kalshi import KalshiClient, event_date

T0 = time.time()
BUDGET = 36 * 60
ET = timezone(timedelta(hours=-5))


def _left():
    return BUDGET - (time.time() - T0)


def _fee(p):
    return math.ceil(round(7 * p * (1 - p), 6)) / 100


def _num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _summ(out, label, pn, prices=None, extra=""):
    n = len(pn)
    if not n:
        out(f"  {label:46} n    0")
        return
    avg = sum(pn) / n * 100
    sd = (sum((x * 100 - avg) ** 2 for x in pn) / max(1, n - 1)) ** 0.5
    z = avg / (sd / math.sqrt(n)) if sd and n > 1 else 0
    h = n // 2
    a = sum(pn[:h]) / max(1, h) * 100
    b = sum(pn[h:]) / max(1, n - h) * 100
    won = sum(1 for x in pn if x > 0)
    pr = f" avg price {sum(prices) / len(prices):.0%}" if prices else ""
    out(f"  {label:46} n {n:4} won {won:4} ({won / n:.0%}){pr} {avg:+5.1f}c z {z:+.1f} "
        f"halves {a:+.1f}/{b:+.1f}{extra}")


def run_study(db, cfg, out=print):
    out("##### STUDY Dec 15 new data sources (branch only) #####")
    http = Http(user_agent(cfg))
    k = KalshiClient(http, cfg["kalshi"]["base_urls"])
    ctx = {}
    for name, fn in (("series", _series), ("timing", _timing), ("forecast", _forecast),
                     ("nbp", _nbp), ("polymarket", _poly), ("hourly", _hourly)):
        if _left() < 60:
            out(f"  {name} skipped: out of time")
            continue
        try:
            fn(k, http, cfg, ctx, out)
        except Exception as e:
            out(f"  {name} failed: {type(e).__name__}: {str(e)[:300]}")
    out(f"  study took {int(time.time() - T0)}s")
    out("##### END STUDY #####")


# ---------------------------------------------------------------- 1. which weather series exist
def _series(k, http, cfg, ctx, out):
    out("-- 1. Kalshi weather series --")
    data = k._get("/series", {"category": "Climate and Weather"})
    ss = data.get("series") or []
    out(f"  {len(ss)} series in Climate and Weather")
    mine = {c["series"] for c in cfg["cities"]}
    groups = defaultdict(list)
    for s in ss:
        t = s.get("ticker") or ""
        if t.startswith("KXHIGH"):
            groups["high"].append(s)
        elif t.startswith("KXLOW"):
            groups["low"].append(s)
        elif "RAIN" in t or "SNOW" in t or "PRECIP" in t:
            groups["rain"].append(s)
    for g, lst in groups.items():
        out(f"  {g}: " + ", ".join(f"{s['ticker']} ({(s.get('title') or '')[:38]})" for s in lst[:40]))
    ctx["high_extra"] = [s["ticker"] for s in groups["high"] if s["ticker"] not in mine]
    ctx["low"] = [s["ticker"] for s in groups["low"]]
    ctx["rain"] = [s["ticker"] for s in groups["rain"]]


# ---------------------------------------------------------------- 2. timing from hourly prices
def _cval(c, key, sub="close"):
    v = c.get(key)
    if isinstance(v, dict):
        x = _num(v.get(sub + "_dollars"))
        if x is not None:
            return x
        x = _num(v.get(sub))
        return x / 100 if x is not None and x > 1 else x
    return None


def _candles(k, series, ticker, start, end, period=60):
    p = {"start_ts": int(start), "end_ts": int(end), "period_interval": period}
    try:
        d = k._get(f"/series/{series}/markets/{ticker}/candlesticks", p)
    except Exception:
        d = k._get(f"/historical/markets/{ticker}/candlesticks", p)
    out = []
    for c in d.get("candlesticks") or []:
        ts = c.get("end_period_ts")
        ya, yb = _cval(c, "yes_ask"), _cval(c, "yes_bid")
        pr = _cval(c, "price")
        out.append((ts, ya, yb, pr))
    return out


def _at(cs, ts):
    """The last candle that ended at or before ts with a usable ask and bid."""
    best = None
    for c in cs:
        if c[0] and c[0] <= ts and c[1] is not None and c[2] is not None and 0 < c[1] <= 1:
            best = c
    return best


def _settled(k, series, days):
    since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    return k._paged_markets({"series_ticker": series, "status": "settled", "min_close_ts": since})


CHECKS = (("day before 6 PM", -1, 18), ("same day 8 AM", 0, 8), ("same day 11 AM", 0, 11),
          ("same day 2 PM", 0, 14))


def _event_favs(k, series, ms, out, errs):
    """For one event: {check: (price paid, won, ticker, mid)} for the favorite side."""
    d = event_date(ms[0].get("event_ticker"))
    if not d:
        return None, {}
    base = datetime(d.year, d.month, d.day, tzinfo=ET)
    start = (base - timedelta(days=1, hours=2)).timestamp()
    end = (base + timedelta(hours=16)).timestamp()
    cs = {}
    for m in ms:
        try:
            cs[m["ticker"]] = _candles(k, series, m["ticker"], start, end)
        except Exception as e:
            errs.append(str(e)[:120])
    res = {}
    for label, dd, hh in CHECKS:
        ts = (base + timedelta(days=dd, hours=hh)).timestamp()
        cands = []
        for m in ms:
            c = _at(cs.get(m["ticker"]) or [], ts)
            if not c:
                continue
            won = (m.get("result") or "").lower() == "yes"
            if len(ms) == 1:
                ya, yb = c[1], c[2]
                if (ya + yb) / 2 >= 0.5:
                    cands.append(((ya + yb) / 2, ya, won, m["ticker"]))
                else:
                    cands.append((1 - (ya + yb) / 2, 1 - yb, not won, m["ticker"]))
            else:
                cands.append(((c[1] + c[2]) / 2, c[1], won, m["ticker"]))
        if cands:
            mid, paid, won, tk = max(cands)
            if 0 < paid < 1:
                res[label] = (paid, won, tk, mid)
    return d, res


def _timing_series(k, series, days, out, store=None):
    ms = _settled(k, series, days)
    ev = defaultdict(list)
    for m in ms:
        ev[m.get("event_ticker")].append(m)
    rows = defaultdict(list)
    errs = []
    for e, lst in sorted(ev.items()):
        if _left() < 300:
            out("  (stopped early: time)")
            break
        d, res = _event_favs(k, series, lst, out, errs)
        for label, v in res.items():
            rows[label].append(v)
        if store is not None and d:
            store[(series, d)] = res
    if errs:
        out(f"  {series}: {len(errs)} price reads failed, first: {errs[0]}")
    return len(ev), rows


def _report_rows(out, name, nev, rows):
    out(f"  {name}: {nev} days")
    for label, _, _ in CHECKS:
        r = rows.get(label) or []
        pn = [(1 - p if w else -p) - _fee(p) for p, w, _, _ in r]
        _summ(out, f"{name} favorite, {label}", pn, [p for p, *_ in r])


def _timing(k, http, cfg, ctx, out):
    out("-- 2. Buying the favorite at different times (Kalshi hourly prices, 1 share, after fee) --")
    store = ctx.setdefault("fav", {})
    allrows = defaultdict(list)
    for c in cfg["cities"]:
        if not c.get("enabled"):
            continue
        nev, rows = _timing_series(k, c["series"], 40, out, store)
        _report_rows(out, c["series"], nev, rows)
        for label, r in rows.items():
            allrows[label] += r
    out("  -- your 5 cities together, by favorite price at that time --")
    for label, _, _ in CHECKS:
        r = allrows.get(label) or []
        for lo, hi in ((0, .5), (.5, .7), (.7, .85), (.85, .95), (.95, 1.01)):
            sub = [x for x in r if lo <= x[0] < hi]
            if sub:
                pn = [(1 - p if w else -p) - _fee(p) for p, w, _, _ in sub]
                _summ(out, f"5 cities {label} {int(lo * 100)}-{int(min(hi, 1) * 100)}c", pn)
    for key, title in (("high_extra", "other cities (highs)"), ("low", "lows"), ("rain", "rain/snow")):
        lst = ctx.get(key) or []
        out(f"  -- {title}: {len(lst)} series --")
        tot = defaultdict(list)
        for s in lst[:8]:
            if _left() < 600:
                out("  (skipping the rest: time)")
                break
            nev, rows = _timing_series(k, s, 25, out)
            if nev:
                _report_rows(out, s, nev, rows)
                for label, r in rows.items():
                    tot[label] += r
        for label, _, _ in CHECKS:
            r = tot.get(label) or []
            pn = [(1 - p if w else -p) - _fee(p) for p, w, _, _ in r]
            if pn:
                _summ(out, f"ALL {title} {label}", pn, [p for p, *_ in r])


# ---------------------------------------------------------------- 3. forecast skill, 2 years
MODELS = ("gfs_hrrr", "ncep_nbm_conus", "gfs_seamless", "ecmwf_ifs025")


def _cli(http, station, years):
    """Official daily highs from NWS climate reports, via Iowa State."""
    hi = {}
    for y in years:
        d = http.get_json("https://mesonet.agron.iastate.edu/json/cli.py",
                          params={"station": station, "year": y}) or {}
        for r in d.get("results") or []:
            v = _num(r.get("high"))
            if v is not None and r.get("valid"):
                hi[r["valid"][:10]] = v
        http.pause(0.5)
    return hi


def _prev_runs(http, c, start, end):
    vars_ = ",".join(["temperature_2m_previous_day1", "temperature_2m_previous_day2"])
    d = http.get_json("https://previous-runs-api.open-meteo.com/v1/forecast", params={
        "latitude": c["lat"], "longitude": c["lon"], "hourly": vars_, "models": ",".join(MODELS),
        "temperature_unit": "fahrenheit", "timezone": "GMT", "start_date": start, "end_date": end})
    h = d.get("hourly") or {}
    times = h.get("time") or []
    off = timedelta(hours=c.get("utc_offset_standard", -5))
    daily = defaultdict(lambda: defaultdict(list))
    for key, vals in h.items():
        if key == "time":
            continue
        m = re.match(r"temperature_2m_previous_day(\d)_?(.*)", key)
        if not m:
            continue
        model = m.group(2) or MODELS[0]
        for t, v in zip(times, vals):
            if v is None:
                continue
            local = datetime.fromisoformat(t) + off
            daily[(model, int(m.group(1)))][local.date().isoformat()].append(v)
    res = {}
    for mk, days in daily.items():
        res[mk] = {d: max(v) for d, v in days.items() if len(v) >= 20}
    return res


def _forecast(k, http, cfg, ctx, out):
    out("-- 3. Forecast misses, Jan 2024 to now (Open-Meteo past runs vs NWS climate report) --")
    out("  miss = forecast high minus official high. fix = subtract the last 30 days' average miss")
    end = (datetime.now(ET).date() - timedelta(days=1)).isoformat()
    tot = defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0])
    for c in cfg["cities"]:
        if not c.get("enabled") or _left() < 400:
            continue
        st = c["station"]
        try:
            truth = _cli(http, st, (2024, 2025, 2026))
        except Exception as e:
            out(f"  {c['name']}: climate reports failed: {str(e)[:150]}")
            continue
        fc = None
        for start in ("2024-01-01", "2025-01-01", "2025-10-01"):
            try:
                fc = _prev_runs(http, c, start, end)
                break
            except Exception as e:
                out(f"  {c['name']}: past runs from {start} failed: {str(e)[:150]}")
        if not fc:
            continue
        out(f"  {c['name']} ({st}): {len(truth)} official highs")
        for (model, lead), days in sorted(fc.items()):
            ds = sorted(d for d in days if d in truth)
            if len(ds) < 30:
                continue
            miss = [days[d] - truth[d] for d in ds]
            fixed, recent = [], []
            for i, d in enumerate(ds):
                prior = [miss[j] for j in range(max(0, i - 30), i)]
                if len(prior) >= 10:
                    fixed.append(abs(miss[i] - sum(prior) / len(prior)))
                    if d >= "2026-10-15":
                        recent.append(miss[i])
            mae = sum(abs(x) for x in miss) / len(miss)
            bias = sum(miss) / len(miss)
            fmae = sum(fixed) / len(fixed) if fixed else float("nan")
            w1 = sum(1 for x in miss if abs(x) <= 1) / len(miss)
            rb = sum(recent) / len(recent) if recent else float("nan")
            out(f"    {model:15} {lead}d ahead n {len(ds):4} from {ds[0]} avg miss {bias:+.1f}F "
                f"typical miss {mae:.1f}F within 1F {w1:.0%} | with 30-day fix {fmae:.1f}F | "
                f"since Oct 15 avg {rb:+.1f}F n {len(recent)}")
            t = tot[(model, lead)]
            t[0] += len(ds); t[1] += mae * len(ds); t[2] += (fmae * len(fixed) if fixed else 0)
            t[3] += bias * len(ds); t[4] += len(fixed)
        # blend of corrected models, 1 day ahead
        ms = [fc.get((m, 1)) for m in MODELS if fc.get((m, 1))]
        if len(ms) >= 2:
            ds = sorted(set.intersection(*[set(x) for x in ms]) & set(truth))
            errs = []
            for i, d in enumerate(ds):
                vals = []
                for x in ms:
                    prior = [x[e] - truth[e] for e in ds[max(0, i - 30):i]]
                    if len(prior) >= 10:
                        vals.append(x[d] - sum(prior) / len(prior))
                if len(vals) == len(ms):
                    errs.append(abs(sum(vals) / len(vals) - truth[d]))
            if errs:
                out(f"    blend of {len(ms)} fixed models 1d ahead: typical miss "
                    f"{sum(errs) / len(errs):.1f}F n {len(errs)}")
    out("  -- all cities --")
    for (model, lead), t in sorted(tot.items()):
        if t[0]:
            out(f"    {model:15} {lead}d ahead n {t[0]:5} avg miss {t[3] / t[0]:+.1f}F typical {t[1] / t[0]:.1f}F"
                f" | with 30-day fix {t[2] / max(1, t[4]):.1f}F")


# ---------------------------------------------------------------- 4. NWS forecast range bulletin
def _nbp(k, http, cfg, ctx, out):
    out("-- 4. NWS NBM forecast range (NBP bulletin) --")
    sess = requests.Session()
    sess.headers["User-Agent"] = user_agent(cfg)
    now = datetime.now(timezone.utc)
    root = "https://nomads.ncep.noaa.gov/pub/data/nccf/com/blend/prod"
    have = []
    for back in range(0, 5):
        d = (now - timedelta(days=back)).strftime("%Y%m%d")
        try:
            r = sess.get(f"{root}/blend.{d}/", timeout=30)
            have.append((d, r.status_code))
        except Exception as e:
            have.append((d, str(e)[:60]))
    out("  days kept on the server: " + ", ".join(f"{d}:{s}" for d, s in have))
    text = None
    for back in range(0, 2):
        d = (now - timedelta(days=back)).strftime("%Y%m%d")
        for hh in ("19", "13", "07", "01"):
            url = f"{root}/blend.{d}/{hh}/text/blend_nbptx.t{hh}z"
            try:
                r = sess.get(url, timeout=120)
            except Exception as e:
                out(f"  {d} {hh}z: {str(e)[:80]}")
                continue
            if r.status_code == 200 and len(r.content) > 1000:
                text = r.text
                out(f"  read {d} {hh}z bulletin, {len(r.content) // 1024} KB")
                break
        if text:
            break
    if not text:
        out("  no bulletin found")
        return
    lines = text.splitlines()
    for c in cfg["cities"]:
        st = c["station"]
        idx = [i for i, ln in enumerate(lines) if ln.strip().startswith(st + " ")]
        if not idx:
            out(f"  {st}: not in bulletin")
            continue
        i = idx[0]
        block = []
        for ln in lines[i:i + 40]:
            if ln.strip() == "" and block:
                break
            block.append(ln)
        keep = [ln for ln in block if re.match(r"\s*(UTC|FHR|TXN|TMP|TSD|TXNP|TXNSD)", ln)]
        out(f"  {st}: " + block[0].strip()[:70])
        for ln in keep[:12]:
            out("    " + ln.rstrip()[:110])


# ---------------------------------------------------------------- 5. Polymarket daily highs
def _nums(s):
    return [int(x) for x in re.findall(r"-?\d+", s or "")]


def _poly(k, http, cfg, ctx, out):
    out("-- 5. Polymarket daily high markets --")
    g = "https://gamma-api.polymarket.com"
    evs = []
    for q in ("highest temperature in NYC", "highest temperature in New York",
              "highest temperature in Chicago", "highest temperature in Miami"):
        try:
            d = http.get_json(g + "/public-search", params={"q": q, "events_status": "closed",
                                                          "limit_per_type": 50}) or {}
            evs += d.get("events") or []
        except Exception as e:
            out(f"  search '{q}' failed: {str(e)[:120]}")
    seen, uniq = set(), []
    for e in evs:
        if e.get("slug") not in seen:
            seen.add(e.get("slug"))
            uniq.append(e)
    out(f"  {len(uniq)} closed events found; examples: " + ", ".join(e.get("slug", "")[:50] for e in uniq[:6]))
    cmp, poly_pn = [], []
    for e in uniq[:40]:
        if _left() < 400:
            break
        slug = e.get("slug") or ""
        m = re.search(r"(nyc|new-york|chicago|miami)-on-([a-z]+)-(\d+)", slug)
        if not m:
            continue
        try:
            full = http.get_json(g + "/events", params={"slug": slug}) or []
            full = full[0] if full else {}
        except Exception:
            continue
        city = {"nyc": "KXHIGHNY", "new-york": "KXHIGHNY", "chicago": "KXHIGHCHI", "miami": "KXHIGHMIA"}[m.group(1)]
        try:
            dt = datetime.strptime(f"{m.group(2)} {m.group(3)} 2026", "%B %d %Y").date()
        except ValueError:
            continue
        if dt > datetime.now(ET).date():
            dt = dt.replace(year=2025)
        ts = datetime(dt.year, dt.month, dt.day, 11, tzinfo=ET).timestamp()
        best = None
        for mk in full.get("markets") or []:
            toks = mk.get("clobTokenIds")
            if isinstance(toks, str):
                toks = re.findall(r"\d{10,}", toks)
            if not toks:
                continue
            try:
                h = http.get_json("https://clob.polymarket.com/prices-history",
                                  params={"market": toks[0], "startTs": int(ts - 7200), "endTs": int(ts), "fidelity": 60}) or {}
            except Exception:
                continue
            hist = h.get("history") or []
            if not hist:
                continue
            p = _num(hist[-1].get("p"))
            outc = mk.get("outcomePrices")
            won = None
            if isinstance(outc, str):
                vals = re.findall(r"[\d.]+", outc)
                won = vals and float(vals[0]) > 0.5
            if p is not None and (best is None or p > best[0]):
                best = (p, won, mk.get("groupItemTitle") or mk.get("question") or "")
        if not best:
            continue
        if best[1] is not None and 0 < best[0] < 1:
            poly_pn.append((1 - best[0] if best[1] else -best[0]))
        kal = (ctx.get("fav") or {}).get((city, dt), {}).get("same day 11 AM")
        if kal:
            cmp.append((city, dt, best, kal))
    _summ(out, "Polymarket favorite at 11 AM ET (no fee)", poly_pn)
    out(f"  days with both Kalshi and Polymarket at 11 AM: {len(cmp)}")
    agree = [x for x in cmp if _nums(x[2][2])[:1] and _nums(x[2][2])[:1][0] in _nums(x[3][2].split("-")[-1])]
    for city, dt, best, kal in cmp[:25]:
        out(f"    {city} {dt}: Polymarket fav '{best[2][:14]}' {best[0]:.0%} won={best[1]} | "
            f"Kalshi fav {kal[2].split('-')[-1]} {kal[3]:.0%} won={kal[1]}")
    out(f"  same favorite bracket (rough match): {len(agree)} of {len(cmp)}")


# ---------------------------------------------------------------- 6. hourly timing from trades
def _hourly(k, http, cfg, ctx, out):
    out("-- 6. Hourly temps: favorite bought 60/30/15/5 min before the hour (last trade +1c) --")
    from .waiting_practice import _side_price, market_trades
    series = ((cfg.get("picks") or {}).get("hourly_practice") or {}).get("series") or []
    res = defaultdict(list)
    n = 0
    for s in series:
        ms = _settled(k, s, 3)
        for m in ms:
            if _left() < 120:
                break
            ct = m.get("close_time")
            try:
                close = datetime.fromisoformat(ct.replace("Z", "+00:00")).timestamp()
            except Exception:
                continue
            try:
                tr = market_trades(k, m["ticker"], close - 3700, close, pages=2)
            except Exception:
                continue
            n += 1
            won = (m.get("result") or "").lower() == "yes"
            tr = sorted(tr, key=lambda t: t.get("created_time") or "")
            for mins in (60, 30, 15, 5):
                cut = close - mins * 60
                last = None
                for t in tr:
                    try:
                        tt = datetime.fromisoformat(t["created_time"].replace("Z", "+00:00")).timestamp()
                    except Exception:
                        continue
                    if tt <= cut:
                        last = _side_price(t, "yes")
                if last is None:
                    continue
                if last >= 0.5:
                    p, w = min(0.99, last + 0.01), won
                else:
                    p, w = min(0.99, 1 - last + 0.01), not won
                res[(mins, p >= 0.85 and p < 0.95)].append((1 - p if w else -p) - _fee(p))
                res[(mins, None)].append((1 - p if w else -p) - _fee(p))
    out(f"  {n} settled hourly markets read (last 3 days)")
    for mins in (60, 30, 15, 5):
        _summ(out, f"hourly favorite {mins} min before, all", res.get((mins, None)) or [])
        _summ(out, f"hourly favorite {mins} min before, 85-95c", res.get((mins, True)) or [])
