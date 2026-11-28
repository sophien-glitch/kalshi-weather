"""One-off backtest (not part of the app): replays the app's saved weather chances and
Kalshi's saved prices against how markets settled, under different pick rules.
Reads the saved database only, changes nothing."""
import math
import sqlite3
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta

sys.path.insert(0, ".")
from kweather.fees import fee_per_contract  # noqa: E402
from kweather.model import yes_range  # noqa: E402

db = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "data/weather.db")
db.row_factory = sqlite3.Row
q = lambda s, a=(): db.execute(s, a).fetchall()  # noqa: E731
OFF = {"New York": -5, "Chicago": -6, "Miami": -5, "Austin": -6, "Denver": -7}
STAKE, MIN_EV, MIN_PX, MAX_PX, MIN_SIZE = 10, 0.05, 0.10, 0.97, 20


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


rng_of, res, actual = {}, {}, {}
for r in q("""SELECT ticker, city, market_date, label, strike_type, floor, cap FROM market_snapshots
              WHERE category='weather' GROUP BY ticker"""):
    rng_of[r["ticker"]] = yes_range(dict(r))[0]
for r in q("SELECT ticker, result, settled_value FROM settlements WHERE result IN ('yes','no')"):
    res[r["ticker"]] = r["result"] == "yes"
    try:
        actual[r["ticker"]] = float(r["settled_value"])
    except (TypeError, ValueError):
        pass

rows = q("""SELECT b.run_id, b.evaluated_at, b.city, b.ticker, b.market_date, b.app_yes, b.market_yes,
                   b.used_yes, b.anchor_f, b.model_version, s.yes_ask, s.no_ask, s.yes_bid,
                   s.yes_ask_size, s.no_ask_size
            FROM weather_blend b JOIN market_snapshots s ON s.run_id=b.run_id AND s.ticker=b.ticker
            WHERE b.app_yes IS NOT NULL AND b.market_yes IS NOT NULL ORDER BY b.evaluated_at""")
rows = [dict(r) for r in rows if r["ticker"] in res]
for r in rows:
    loc = ts(r["evaluated_at"]) + timedelta(hours=OFF.get(r["city"], -5))
    r["same_day"] = loc.date().isoformat() == r["market_date"]
    r["y"] = res[r["ticker"]]
print("rows with a settled result and prices:", len(rows), " markets:", len({r["ticker"] for r in rows}))

# ---------- learned center and width, out of sample (only earlier days) ----------
city_day_high = {}
for r in rows:
    if r["ticker"] in actual:
        city_day_high[(r["city"], r["market_date"])] = actual[r["ticker"]]
evening = {}  # (city, date) -> app's middle at the last run before 6 PM local the evening before
for r in rows:
    if r["anchor_f"] is None:
        continue
    loc = ts(r["evaluated_at"]) + timedelta(hours=OFF[r["city"]])
    cut = datetime.fromisoformat(r["market_date"]) - timedelta(hours=6)
    if loc.replace(tzinfo=None) <= cut:
        evening[(r["city"], r["market_date"])] = r["anchor_f"]


def learned(city, day, prior_sd=2.0, k=5, floor=1.2):
    miss = [city_day_high[(c, d)] - a for (c, d), a in evening.items()
            if c == city and d < day and (c, d) in city_day_high]
    n = len(miss)
    if n == 0:
        return 0.0, prior_sd, 0
    m = st.mean(miss)
    bias = m * n / (n + k)
    var = sum((x - m) ** 2 for x in miss) / n
    sd = max(floor, math.sqrt((n * var + k * prior_sd ** 2) / (n + k)))
    return max(-4, min(4, bias)), sd, n


def _p(rng, mu, sd):
    lo, hi = rng
    p_hi = 1.0 if hi is None else ncdf((hi + 0.5 - mu) / sd)
    p_lo = 0.0 if lo is None else ncdf((lo - 0.5 - mu) / sd)
    return max(0.0, min(1.0, p_hi - p_lo))


def new_app_yes(r, tails=0.0):
    rng = rng_of.get(r["ticker"])
    if not rng or r["anchor_f"] is None or r["same_day"]:
        return None
    b, sd, _ = learned(r["city"], r["market_date"])
    mu = r["anchor_f"] + b
    return (1 - tails) * _p(rng, mu, sd) + tails * _p(rng, mu, sd * 2.5)


print("\n== learned per city (from all settled days) ==")
for c in OFF:
    b, sd, n = learned(c, "9999")
    print(f"  {c:<9} days {n}  warm/cold lean {b:+.1f}°F  typical miss {sd:.1f}°F")

# ---------- how well each chance predicted (Brier: lower is better) ----------
print("\n== accuracy, day before (Brier score, lower is better) ==")
acc = defaultdict(list)
for r in rows:
    if r["same_day"]:
        continue
    na = new_app_yes(r)
    if na is None:
        continue
    y = 1.0 if r["y"] else 0.0
    acc["app now"].append((r["app_yes"] - y) ** 2)
    acc["app new"].append((na - y) ** 2)
    acc["kalshi"].append((r["market_yes"] - y) ** 2)
    acc["blend now (30% app)"].append((r["used_yes"] - y) ** 2)
    for w in (0.3, 0.15):
        acc[f"blend new ({int(w*100)}% app)"].append((w * na + (1 - w) * r["market_yes"] - y) ** 2)
for k, v in acc.items():
    print(f"  {k:<22} {st.mean(v):.4f}  (n {len(v)})")


# ---------- pick rules ----------
def picks(rule):
    taken, out = set(), []
    for r in rows:
        p_yes = rule["p"](r)
        if p_yes is None:
            continue
        no_ask = r["no_ask"] if r["no_ask"] is not None else (1 - r["yes_bid"] if r["yes_bid"] is not None else None)
        for side, prob, px, size in (("yes", p_yes, r["yes_ask"], r["yes_ask_size"]),
                                     ("no", 1 - p_yes, no_ask, r["no_ask_size"])):
            if (r["ticker"], side) in taken or px is None or not (MIN_PX <= px <= MAX_PX):
                continue
            if size is not None and size < MIN_SIZE:
                continue
            if px < rule.get("min_px", 0):
                continue
            if rule.get("max_gap") is not None and abs(r["app_yes"] - r["market_yes"]) >= rule["max_gap"]:
                continue
            if rule.get("only") == "day before" and r["same_day"]:
                continue
            if rule.get("only") == "same day" and not r["same_day"]:
                continue
            fee = fee_per_contract(px, STAKE)
            ev = prob - px - fee
            if ev < MIN_EV:
                continue
            taken.add((r["ticker"], side))
            won = r["y"] if side == "yes" else not r["y"]
            pnl = (1 - px - fee) if won else -(px + fee)
            out.append((r, side, px, won, pnl))
    return out


def blendw(w, new=False, tails=0.0, same_day_old=False):
    def f(r):
        if same_day_old and r["same_day"]:
            return r["used_yes"]
        a = new_app_yes(r, tails) if new else r["app_yes"]
        if a is None:
            return None
        return w * a + (1 - w) * r["market_yes"]
    return f


RULES = [
    ("A. today's rule (30% app)", {"p": lambda r: r["used_yes"]}),
    ("B. 15% app", {"p": blendw(0.15)}),
    ("C. today's + skip big gaps (25+ pts)", {"p": lambda r: r["used_yes"], "max_gap": 0.25}),
    ("D. today's + no bets under 20c", {"p": lambda r: r["used_yes"], "min_px": 0.20}),
    ("E. C + D", {"p": lambda r: r["used_yes"], "max_gap": 0.25, "min_px": 0.20}),
    ("F. 15% app + no bets under 20c", {"p": blendw(0.15), "min_px": 0.20}),
    ("G. new center/width, day before, 30% app", {"p": blendw(0.3, True)}),
    ("H. G + no bets under 20c", {"p": blendw(0.3, True), "min_px": 0.20}),
    ("I. new, 15% app, no bets under 20c", {"p": blendw(0.15, True), "min_px": 0.20}),
    ("J. G with the app's 15% fat tails", {"p": blendw(0.3, True, 0.15)}),
    ("K. G day before + today's same day, no <20c", {"p": blendw(0.3, True, 0, True), "min_px": 0.20}),
    ("L. J day before + today's same day, no <20c", {"p": blendw(0.3, True, 0.15, True), "min_px": 0.20}),
]
print("\n== pick rules replayed (first time each market/side would have been a pick; $ per 10-contract bet) ==")
for name, rule in RULES:
    for only in (None, "day before", "same day"):
        rr = dict(rule, only=only)
        ps = picks(rr)
        if not ps:
            print(f"  {name:<44} {only or 'all':<10} no picks")
            continue
        n = len(ps)
        won = sum(1 for p in ps if p[3])
        pnl = sum(p[4] for p in ps) * STAKE
        staked = sum((p[2] + fee_per_contract(p[2], STAKE)) for p in ps) * STAKE
        print(f"  {name:<44} {only or 'all':<10} picks {n:>4}  won {100*won/n:>3.0f}%  "
              f"pnl ${pnl:+7.2f}  return {100*pnl/staked:+5.1f}%")


# ---------- official high minus the best reading of the whole day, per station ----------
print("\n== official high minus the day's best reading (all readings), per city ==")
for c, off in OFF.items():
    days = defaultdict(list)
    for r in q("SELECT obs_time, temp_f FROM observations WHERE city=?", (c,)):
        if r["temp_f"] is None:
            continue
        t = ts(r["obs_time"]) + timedelta(hours=off)
        days[t.date().isoformat()].append(r["temp_f"])
    gaps, per = defaultdict(int), []
    for d, xs in days.items():
        v = city_day_high.get((c, d))
        if v is None or len(xs) < 12:
            continue
        gaps[int(round(v)) - math.floor(max(xs) + 0.5)] += 1
        per.append(len(xs))
    n = sum(gaps.values())
    if n:
        print(f"  {c:<9} days {n}  readings/day ~{st.median(per):.0f}  " +
              "  ".join(f"{g:+d}: {100*k/n:.0f}%" for g, k in sorted(gaps.items())))
