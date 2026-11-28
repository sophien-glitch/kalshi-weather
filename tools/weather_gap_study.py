"""One-off study (not part of the app): when the app's weather chance and Kalshi's
differ a lot, who has been right? Reads the saved database only, changes nothing."""
import math
import sqlite3
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
from kweather.model import yes_range  # noqa: E402

db = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "data/weather.db")
db.row_factory = sqlite3.Row
q = lambda s, a=(): db.execute(s, a).fetchall()  # noqa: E731

OFF = {"New York": -5, "Chicago": -6, "Miami": -5, "Austin": -6, "Denver": -7}
STN = {"New York": "KNYC", "Chicago": "KMDW", "Miami": "KMIA", "Austin": "KAUS", "Denver": "KDEN"}


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


# settled weather markets
mk = {}
for r in q("""SELECT ticker, city, market_date, label, strike_type, floor, cap FROM market_snapshots
              WHERE category='weather' GROUP BY ticker"""):
    rng, _ = yes_range(dict(r))
    mk[r["ticker"]] = (r["city"], r["market_date"], rng)
res = {r["ticker"]: (r["result"], r["settled_value"]) for r in q("SELECT * FROM settlements")}
actual = {}
for t, (c, d, _) in mk.items():
    if t in res and res[t][1] not in (None, ""):
        try:
            actual[(c, d)] = float(res[t][1])
        except ValueError:
            pass
print("settled weather markets:", sum(1 for t in mk if t in res and res[t][0] in ("yes", "no")),
      "city-days with official high:", len(actual))

# ---------- A. app vs Kalshi by gap size ----------
print("\n== A. app vs Kalshi, by size of disagreement (one row per market per run) ==")
rows = q("""SELECT b.*, s.result FROM weather_blend b JOIN settlements s ON s.ticker=b.ticker
            WHERE s.result IN ('yes','no') AND b.app_yes IS NOT NULL AND b.market_yes IS NOT NULL""")
buck = defaultdict(lambda: defaultdict(list))
for r in rows:
    c = r["city"]
    loc = ts(r["evaluated_at"]) + timedelta(hours=OFF.get(c, -5))
    phase = "same day" if loc.date().isoformat() == r["market_date"] else "day before+"
    y = 1.0 if r["result"] == "yes" else 0.0
    g = abs(r["app_yes"] - r["market_yes"])
    b = "40+ pts" if g >= .4 else "25-40" if g >= .25 else "15-25" if g >= .15 else "under 15"
    for key in [(phase, b), ("all", b), (phase + " " + (r["model_version"] or "?"), b)]:
        buck[key]["app"].append((r["app_yes"] - y) ** 2)
        buck[key]["mkt"].append((r["market_yes"] - y) ** 2)
        buck[key]["used"].append((r["used_yes"] - y) ** 2)
        # who was on the right side of the other
        buck[key]["app_closer"].append(1 if abs(r["app_yes"] - y) < abs(r["market_yes"] - y) else 0)
        buck[key]["tickers"].append(r["ticker"])
for key in sorted(buck):
    v = buck[key]
    print(f"{key[0]:<28} gap {key[1]:<9} rows {len(v['app']):>5} markets {len(set(v['tickers'])):>4}  "
          f"Brier app {st.mean(v['app']):.3f} kalshi {st.mean(v['mkt']):.3f} used {st.mean(v['used']):.3f}  "
          f"app closer {100*st.mean(v['app_closer']):.0f}%")

# ---------- B. practice weather picks by gap ----------
print("\n== B. practice weather picks (settled) by app-vs-price gap ==")
pk = q("""SELECT * FROM picks WHERE category='weather' AND result IN ('won','lost')""")
bb = defaultdict(lambda: [0, 0, 0.0])
for p in pk:
    g = abs(p["prob"] - p["price"])
    b = "25+ pts" if g >= .25 else "15-25" if g >= .15 else "8-15" if g >= .08 else "under 8"
    bb[b][0] += 1
    bb[b][1] += p["result"] == "won"
    bb[b][2] += p["pnl_dollars"] or 0
for b, (n, w, pnl) in sorted(bb.items()):
    print(f"gap {b:<8} picks {n:>4} won {w:>4} ({100*w/n:.0f}%)  pnl ${pnl:+.2f}")

# ---------- C. forecast miss per city ----------
print("\n== C. official high minus the app's forecast middle (anchor) ==")
for c in OFF:
    for label, hour, dayoff in [("evening before 6 PM", 18, -1), ("morning of 10 AM", 10, 0)]:
        miss = []
        for (cc, d), v in actual.items():
            if cc != c:
                continue
            dd = datetime.fromisoformat(d)
            cut = (dd + timedelta(days=dayoff, hours=hour) - timedelta(hours=OFF[c])).replace(tzinfo=timezone.utc)
            r = q("""SELECT anchor_f FROM weather_blend WHERE city=? AND market_date=? AND evaluated_at<=?
                     AND anchor_f IS NOT NULL ORDER BY evaluated_at DESC LIMIT 1""",
                  (c, d, cut.isoformat(timespec="seconds")))
            if r:
                miss.append(v - r[0]["anchor_f"])
        if len(miss) >= 2:
            print(f"{c:<9} {label:<20} days {len(miss):>3}  avg {st.mean(miss):+.1f}°F  "
                  f"typical miss (sd) {st.pstdev(miss):.1f}°F  worst {max(miss, key=abs):+.1f}")
        else:
            print(f"{c:<9} {label:<20} days {len(miss)}")

# ---------- D. Kalshi's middle vs the app's middle ----------
print("\n== D. whose middle was closer: Kalshi's implied high vs the app's anchor ==")
for c in OFF:
    for label, hour, dayoff in [("evening before", 18, -1), ("morning of", 10, 0)]:
        a_err, k_err = [], []
        for (cc, d), v in actual.items():
            if cc != c:
                continue
            dd = datetime.fromisoformat(d)
            cut = (dd + timedelta(days=dayoff, hours=hour) - timedelta(hours=OFF[c])).replace(tzinfo=timezone.utc)
            cut = cut.isoformat(timespec="seconds")
            br = q("""SELECT run_id, anchor_f FROM weather_blend WHERE city=? AND market_date=? AND evaluated_at<=?
                      AND anchor_f IS NOT NULL ORDER BY evaluated_at DESC LIMIT 1""", (c, d, cut))
            if not br:
                continue
            snaps = q("""SELECT ticker, yes_bid, yes_ask FROM market_snapshots WHERE run_id=? AND city=?
                         AND market_date=?""", (br[0]["run_id"], c, d))
            tot, mean = 0.0, 0.0
            for s in snaps:
                rng = mk.get(s["ticker"], (None, None, None))[2]
                if not rng or s["yes_bid"] is None or s["yes_ask"] is None:
                    continue
                lo, hi = rng
                mid = (lo + hi) / 2 if lo is not None and hi is not None else (hi - 1 if lo is None else lo + 1)
                p = (s["yes_bid"] + s["yes_ask"]) / 2
                tot += p
                mean += p * mid
            if tot > .5:
                k_err.append(abs(v - mean / tot))
                a_err.append(abs(v - br[0]["anchor_f"]))
        if a_err:
            print(f"{c:<9} {label:<15} days {len(a_err):>3}  avg miss app {st.mean(a_err):.1f}°F  kalshi {st.mean(k_err):.1f}°F")

# ---------- E. official high vs the app's best reading ----------
print("\n== E. official high minus the best reading the app saw that day ==")
for c in OFF:
    gaps, per_day = defaultdict(int), []
    for (cc, d), v in actual.items():
        if cc != c:
            continue
        start = (datetime.fromisoformat(d) - timedelta(hours=OFF[c])).replace(tzinfo=timezone.utc)
        vals = [r["temp_f"] for r in q("SELECT obs_time, temp_f FROM observations WHERE station=?", (STN[c],))
                if r["temp_f"] is not None and start <= ts(r["obs_time"]) < start + timedelta(days=1)]
        if len(vals) < 12:
            continue
        per_day.append(len(vals))
        gaps[int(round(v)) - math.floor(max(vals) + 0.5)] += 1
    n = sum(gaps.values())
    if n:
        print(f"{c:<9} days {n:>3}  readings/day ~{st.median(per_day):.0f}  " +
              "  ".join(f"{k:+d}:{100*gaps[k]/n:.0f}%" for k in sorted(gaps)))

# ---------- F. today ----------
print("\n== F. today, Austin and Chicago ==")
last = q("SELECT MAX(run_id) r FROM weather_blend")[0]["r"]
for c in ("Austin", "Chicago"):
    loc_today = (datetime.now(timezone.utc) + timedelta(hours=OFF[c])).date().isoformat()
    start = (datetime.fromisoformat(loc_today) - timedelta(hours=OFF[c])).replace(tzinfo=timezone.utc)
    obs = [(ts(r["obs_time"]) + timedelta(hours=OFF[c]), r["temp_f"])
           for r in q("SELECT obs_time, temp_f FROM observations WHERE station=? ORDER BY obs_time", (STN[c],))
           if ts(r["obs_time"]) >= start - timedelta(hours=12)]
    print(f"\n{c} {loc_today}: readings since yesterday evening (local standard time):")
    print("  " + ", ".join(f"{t:%H:%M} {v:.0f}" for t, v in obs[-40:]))
    m6 = q("SELECT obs_time, max6_f FROM obs_max6 WHERE station=? ORDER BY obs_time DESC LIMIT 4", (STN[c],))
    print("  6-hour maxima:", [(r["obs_time"][11:16], round(r["max6_f"], 1)) for r in m6])
    for d in (loc_today,):
        pts = q("""SELECT fetched_at, source, model, high_f, rest_max_f FROM point_forecasts
                   WHERE city=? AND market_date=? ORDER BY fetched_at DESC LIMIT 12""", (c, d))
        print("  point forecasts (newest first):",
              [(r["fetched_at"][11:16], r["source"], r["high_f"], r["rest_max_f"]) for r in pts])
        nws = q("SELECT fetched_at, high_f FROM official_forecasts WHERE city=? AND market_date=? ORDER BY fetched_at DESC LIMIT 3", (c, d))
        print("  NWS forecast:", [(r["fetched_at"][11:16], r["high_f"]) for r in nws])
        for r in q("""SELECT ensemble, AVG(high_f) a, MIN(high_f) lo, MAX(high_f) hi, COUNT(*) n FROM forecast_members
                      WHERE city=? AND market_date=? AND fetched_at=(SELECT MAX(fetched_at) FROM forecast_members
                      WHERE city=? AND market_date=?) GROUP BY ensemble""", (c, d, c, d)):
            print(f"  ensemble {r['ensemble']}: avg {r['a']:.1f} range {r['lo']:.0f}-{r['hi']:.0f} ({r['n']})")
        print("  latest run, per range: app / kalshi / used, anchor")
        for r in q("""SELECT b.*, s.label FROM weather_blend b JOIN (SELECT ticker, MAX(label) label FROM market_snapshots
                      GROUP BY ticker) s ON s.ticker=b.ticker WHERE b.run_id=? AND b.city=? AND b.market_date=?""",
                   (last, c, d)):
            print(f"    {r['label']:<14} app {r['app_yes']:.2f}  kalshi {r['market_yes'] or 0:.2f}  used {r['used_yes']:.2f}  anchor {r['anchor_f']}")
    # this city's last 10 days: forecast anchor (evening before) vs official
    print("  last settled days: official / app's evening-before middle / Kalshi's favourite then")
    for (cc, d), v in sorted(actual.items())[-60:]:
        if cc != c:
            continue
        dd = datetime.fromisoformat(d)
        cut = (dd - timedelta(days=1, hours=-18) - timedelta(hours=OFF[c])).replace(tzinfo=timezone.utc)
        br = q("""SELECT run_id, anchor_f FROM weather_blend WHERE city=? AND market_date=? AND evaluated_at<=?
                  ORDER BY evaluated_at DESC LIMIT 1""", (c, d, cut.isoformat(timespec="seconds")))
        fav = ""
        if br:
            s = q("""SELECT label, yes_bid, yes_ask FROM market_snapshots WHERE run_id=? AND city=? AND market_date=?
                     ORDER BY (yes_bid+yes_ask) DESC LIMIT 1""", (br[0]["run_id"], c, d))
            if s:
                fav = f"{s[0]['label']} at {100*(s[0]['yes_bid']+s[0]['yes_ask'])/2:.0f}%"
        print(f"    {d}: {v:.0f}  app {br[0]['anchor_f'] if br else '-'}  kalshi {fav}")

# ---------- G. her own weather bets ----------
print("\n== G. your weather bets from Kalshi (settled) ==")
br = q("""SELECT * FROM bet_results WHERE ticker LIKE 'KXHIGH%' OR ticker LIKE 'KXLOW%' OR ticker LIKE 'KXRAIN%'
          OR ticker LIKE 'KXTEMP%' OR ticker LIKE 'KXSNOW%'""")
print("rows:", len(br), "statuses:", dict(__import__("collections").Counter(r["status"] for r in br)))
grp = defaultdict(lambda: [0, 0, 0.0, 0])
for r in br:
    ser = (r["ticker"] or "").split("-")[0]
    for key in (ser, f"side {r['side']}", f"followed app pick={r['followed_pick']}",
                f"price {'<30c' if (r['price'] or 0) < .3 else '30-60c' if (r['price'] or 0) < .6 else '60c+'}"):
        g = grp[key]
        g[0] += 1
        g[1] += (r["pnl"] or 0) > 0
        g[2] += r["pnl"] or 0
        g[3] += r["status"] == "sold"
for k, (n, w, pnl, sold) in sorted(grp.items()):
    print(f"  {k:<28} bets {n:>4}  made money {w:>4}  sold early {sold:>3}  pnl ${pnl:+.2f}")
print("  each settled high-temp bet: day, city range, side, price, official high, distance outside range")
for r in sorted(br, key=lambda r: r["day"] or ""):
    t = r["ticker"] or ""
    if not t.startswith("KXHIGH"):
        continue
    m = q("SELECT * FROM bet_markets WHERE ticker=?", (t,))
    if not m:
        continue
    rng, _ = yes_range(dict(m[0]))
    v = m[0]["expiration_value"]
    dist = ""
    try:
        v = float(v)
        lo, hi = rng
        dist = (0 if (lo is None or v >= lo) and (hi is None or v <= hi)
                else (v - hi) if hi is not None and v > hi else (v - lo))
    except (TypeError, ValueError):
        pass
    print(f"    {r['day']} {t.split('-')[0][6:]:<4} {m[0]['label']:<14} {str(r['side']):<3} {(r['price'] or 0):.2f} "
          f"{str(r['status']):<6} high {v} off {dist} pnl {(r['pnl'] or 0):+.2f} pick={r['followed_pick']}")

# ---------- H. app practice weather picks ----------
print("\n== H. app practice weather picks (settled) by city, side, lead ==")
hh = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
for p in pk:
    lead = "same day"
    try:
        c = p["city"]
        loc = ts(p["created_at"]) + timedelta(hours=OFF.get(c, -5))
        lead = "same day" if loc.date().isoformat() == p["market_date"] else "day before+"
    except Exception:
        pass
    for key in (p["city"], f"side {p['side']}", lead, p["model_version"] or "?",
                f"{p['city']} {p['side']} {lead}"):
        g = hh[key]
        g[0] += 1
        g[1] += p["result"] == "won"
        g[2] += p["pnl_dollars"] or 0
        g[3] += p["prob"] or 0
        g[4] += p["price"] or 0
for k, (n, w, pnl, pr, px) in sorted(hh.items()):
    print(f"  {k:<32} picks {n:>4} won {100*w/n:>3.0f}%  app said {100*pr/n:>3.0f}%  price {100*px/n:>3.0f}c  pnl ${pnl:+.2f}")
