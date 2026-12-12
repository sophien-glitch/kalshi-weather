"""One-off backtest (not part of the app): did NBA prop picks that Polymarket priced higher
than Kalshi win more often than the rest?

For each finished NBA prop pick since START, it finds Polymarket's market for the same player,
stat and line (Polymarket's public market list), then reads Polymarket's best buy and sell
price at the moment the pick was first shown, from PMXT's free hourly archive of every
Polymarket order book change. Prints totals only. Reads the saved database, changes nothing,
and never touches any account.

    python tools/poly_backtest.py data/weather.db
"""
import json
import os
import sqlite3
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, ".")
from kweather.kinds import same_market  # noqa: E402
from kweather.polymarket import NBA_SERIES, parse_market, pick_key, price_for  # noqa: E402

START = os.environ.get("PB_START", "2026-12-05")
GAMMA = "https://gamma-api.polymarket.com"
ARCHIVE = ["https://r2v2.pmxt.dev/{n}", "https://r2v2.pmxt.dev/Polymarket/v2/{n}",
           "https://archive.pmxt.dev/Polymarket/v2/{n}"]
MAX_SPREAD = 0.10
UA = {"user-agent": "kalshi-weather-backtest (read-only)", "accept": "application/json"}
S = requests.Session()
S.headers.update(UA)


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


def get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            print(f"  {url} answered {r.status_code}")
        except requests.RequestException as e:
            print(f"  {url}: {e}")
        time.sleep(2 * (i + 1))
    return None


if os.environ.get("PB_SOURCE") == "live":
    d = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "data/weather.db")
    for q in ("SELECT COUNT(*), MAX(fetched_at) FROM poly_props",
              "SELECT verdict, COUNT(*) FROM poly_check GROUP BY verdict",
              """SELECT c.verdict, p.result, COUNT(*) FROM poly_check c JOIN picks p
                 ON p.ticker=c.ticker AND p.side=c.side GROUP BY 1, 2""",
              "SELECT bid IS NULL, ask IS NULL, COUNT(*) FROM poly_props GROUP BY 1, 2",
              """SELECT CASE WHEN ask-bid <= 0.02 THEN 'a <=2c' WHEN ask-bid <= 0.05 THEN 'b <=5c'
                 WHEN ask-bid <= 0.10 THEN 'c <=10c' WHEN ask-bid <= 0.30 THEN 'd <=30c' ELSE 'e >30c' END,
                 COUNT(*), ROUND(AVG(volume)), ROUND(AVG(last), 2) FROM poly_props
                 WHERE bid IS NOT NULL AND ask IS NOT NULL GROUP BY 1""",
              "SELECT stat, COUNT(*), SUM(ask-bid <= 0.10) FROM poly_props GROUP BY 1",
              "SELECT * FROM poly_props ORDER BY fetched_at DESC LIMIT 4",
              "SELECT * FROM poly_check LIMIT 3"):
        try:
            print(q.split()[1:4], d.execute(q).fetchall())
        except sqlite3.Error as e:
            print("error:", e)
    sys.exit(0)

if os.environ.get("PB_SOURCE") == "probe":
    for host in ("https://r2v2.pmxt.dev", "https://r2.pmxt.dev", "https://archive.pmxt.dev", "https://pmxt.dev"):
        for path in ("/", "/Polymarket/v2", "/polymarket_orderbook_2026-04-14T12.parquet",
                     "/polymarket_orderbook_2026-11-20T12.parquet", "/polymarket_orderbook_2026-12-05T12.parquet",
                     "/Polymarket/v2/polymarket_orderbook_2026-12-05T12.parquet"):
            try:
                r = S.get(host + path, timeout=20, stream=True, headers={"accept": "*/*"})
                body = r.raw.read(400, decode_content=True) if r.status_code != 200 or "html" in r.headers.get("content-type", "") else b""
                print(f"{host}{path}: {r.status_code} {r.headers.get('content-type')} {r.headers.get('content-length')} {body[:400]!r}")
                r.close()
            except requests.RequestException as e:
                print(f"{host}{path}: {type(e).__name__}")
    sys.exit(0)

# ---------- the app's finished NBA prop picks ----------
db = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "data/weather.db")
db.row_factory = sqlite3.Row
picks = []
for r in db.execute("""SELECT ticker, side, label, price, created_at, result, pnl_dollars FROM picks
                       WHERE category='props' AND created_at >= ? AND result IN ('won','lost')""", (START,)):
    if not NBA_SERIES.get(same_market(r["ticker"]).split("-")[0]):
        continue
    key = pick_key(r["ticker"], r["label"])
    if key:
        picks.append(dict(r, key=key, at=ts(r["created_at"])))
print(f"Finished NBA prop picks since {START}: {len(picks)}")
if not picks:
    sys.exit(0)

# ---------- Polymarket's markets for those games ----------
days = sorted({p["key"][3] for p in picks})
lo = (datetime.fromisoformat(days[0]) - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z")
hi = (datetime.fromisoformat(days[-1]) + timedelta(days=2)).strftime("%Y-%m-%dT00:00:00Z")
events = {}
for closed in ("true", "false"):
    off = 0
    while True:
        page = get(GAMMA + "/events", {"series_id": "10345", "closed": closed, "limit": 50, "offset": off,
                                       "end_date_min": lo, "end_date_max": hi})
        if not page:
            break
        before = len(events)
        for e in page:
            events[e.get("slug")] = e
        print(f"  closed={closed} offset {off}: {len(page)} games, {len(events) - before} new")
        if len(page) < 50 or len(events) == before or off >= 1500:
            break
        off += 50
print(f"Polymarket NBA games between {lo[:10]} and {hi[:10]}: {len(events)}")

token = {}   # (player, stat, line, day) -> Yes outcome token id
cond = {}    # Yes token -> condition id
for e in events.values():
    for m in e.get("markets") or []:
        row = parse_market(m, e.get("slug") or "")
        if not row:
            continue
        try:
            outs, toks = json.loads(m.get("outcomes") or "[]"), json.loads(m.get("clobTokenIds") or "[]")
            yes = toks[[o.lower() for o in outs].index("yes")]
        except (ValueError, IndexError, TypeError):
            continue
        token[(row["player"], row["stat"], row["line"], row["game_day"])] = str(yes)
        cond[str(yes)] = m.get("conditionId")
print(f"Polymarket prop lines found: {len(token)}")
for p in picks:
    p["tok"] = token.get(p["key"])
listed = [p for p in picks if p["tok"]]
print(f"Picks with the same line on Polymarket: {len(listed)} of {len(picks)}")

# ---------- prices at the moment each pick was shown ----------
if os.environ.get("PB_SOURCE") == "trades":
    # Polymarket's public trade history: the last trade before the pick was shown.
    cache = {}
    for i, p in enumerate(listed, 1):
        c = cond.get(p["tok"])
        if not c:
            continue
        at = int(p["at"].timestamp())
        if c not in cache:
            rows = []
            for off in range(0, 3000, 500):
                page = get("https://data-api.polymarket.com/trades",
                           {"market": c, "limit": 500, "offset": off, "takerOnly": "false"})
                if not page:
                    break
                rows += page
                if len(page) < 500:
                    break
            cache[c] = rows
            if len(cache) <= 2:
                print(f"  sample trade: {str(rows[:1])[:400]}")
        yes = []
        for t in cache[c]:
            try:
                ts_, pr = int(t["timestamp"]), float(t["price"])
            except (KeyError, TypeError, ValueError):
                continue
            pr = pr if str(t.get("asset")) == p["tok"] else 1 - pr
            yes.append((ts_, pr))
        yes.sort()
        before = [x for x in yes if x[0] <= at]
        p["trades_3h"] = len([x for x in before if x[0] >= at - 3 * 3600])
        p["trades_all"] = len(yes)
        if before:
            p["bid"] = p["ask"] = before[-1][1]
            p["age_min"] = (at - before[-1][0]) / 60
        if i % 100 == 0:
            print(f"  {i} of {len(listed)} picks looked up")
    print(f"Picks with a Polymarket trade before the pick: {len([p for p in listed if 'bid' in p])}")
    tr = sorted(p["trades_3h"] for p in listed if "trades_3h" in p)
    if tr:
        print(f"Trades in the 3 hours before a pick: median {tr[len(tr) // 2]}, none for {tr.count(0)} picks")
    listed_done = True
elif os.environ.get("PB_SOURCE") == "clob":
    # Polymarket's own minute-by-minute price history (mid price, no buy/sell spread).
    n = 0
    for p in listed:
        at = int(p["at"].timestamp())
        h = get("https://clob.polymarket.com/prices-history",
                {"market": p["tok"], "startTs": at - 3 * 3600, "endTs": at + 60, "fidelity": 1})
        pts = [x for x in (h or {}).get("history") or [] if x.get("t", 0) <= at]
        n += 1
        if n <= 2:
            print(f"  sample history answer: {str(h)[:300]}")
        if pts:
            last = pts[-1]
            p["bid"] = p["ask"] = float(last["p"])
            p["age_min"] = (at - last["t"]) / 60
    print(f"Picks with a Polymarket price found (price history): {len([p for p in listed if 'bid' in p])}")
    listed_done = True
else:
    listed_done = False
if not listed_done:
    import pyarrow.parquet as pq  # noqa: E402

work = tempfile.mkdtemp()
url_form = None


def hour_file(h):
    """Downloads one hour's archive file; returns its path or None."""
    global url_form
    name = f"polymarket_orderbook_{h.strftime('%Y-%m-%dT%H')}.parquet"
    forms = [url_form] if url_form else ARCHIVE
    for f in forms:
        url = f.format(n=name)
        try:
            with S.get(url, stream=True, timeout=120, headers={"accept": "*/*"}) as r:
                if r.status_code != 200:
                    print(f"  {url} answered {r.status_code}")
                    continue
                path = os.path.join(work, name)
                with open(path, "wb") as out:
                    for chunk in r.iter_content(1 << 20):
                        out.write(chunk)
            url_form = f
            return path
        except requests.RequestException as e:
            print(f"  {url}: {e}")
    return None


def quotes(path, toks):
    """{token: [(time, best_bid, best_ask)]} from one hour file, sorted by time."""
    cols = ["timestamp", "asset_id", "event_type", "best_bid", "best_ask", "bids", "asks"]
    t = pq.read_table(path, columns=cols, filters=[("asset_id", "in", list(toks))]).to_pylist()
    out = defaultdict(list)
    for r in t:
        bb, ba = r["best_bid"], r["best_ask"]
        if (bb is None or ba is None) and r["event_type"] == "book":
            try:
                bids = [float(x["price"]) for x in json.loads(r["bids"] or "[]")]
                asks = [float(x["price"]) for x in json.loads(r["asks"] or "[]")]
                bb, ba = (max(bids) if bids else None), (min(asks) if asks else None)
            except (ValueError, TypeError, KeyError):
                pass
        if bb is None and ba is None:
            continue
        when = r["timestamp"]
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        out[r["asset_id"]].append((when, None if bb is None else float(bb), None if ba is None else float(ba)))
    for v in out.values():
        v.sort()
    return out


first = True
todo = [] if listed_done else listed
for back in range(0, 3):   # the pick's own hour, then up to 2 hours before it
    need = defaultdict(set)
    for p in todo:
        need[(p["at"] - timedelta(hours=back)).replace(minute=0, second=0, microsecond=0)].add(p["tok"])
    print(f"Pass {back + 1}: {len(todo)} picks across {len(need)} archive hours")
    got = {}

    def one(h):
        global first
        path = hour_file(h)
        if not path:
            return h, None
        try:
            if first:
                first = False
                sch = pq.read_schema(path)
                print("  archive columns:", ", ".join(f"{f.name}:{f.type}" for f in sch))
            return h, quotes(path, need[h])
        finally:
            os.remove(path)

    hours = sorted(need)
    with ThreadPoolExecutor(4) as pool:
        for i, (h, q) in enumerate(pool.map(one, hours), 1):
            if q is not None:
                got[h] = q
            if i % 10 == 0 or i == len(hours):
                print(f"  {i} of {len(hours)} hours read ({h:%b %d %H}:00 UTC)")
    left = []
    for p in todo:
        h = (p["at"] - timedelta(hours=back)).replace(minute=0, second=0, microsecond=0)
        rows = [q for q in got.get(h, {}).get(p["tok"], []) if q[0] <= p["at"]]
        if rows:
            p["bid"], p["ask"] = rows[-1][1], rows[-1][2]
            p["age_min"] = (p["at"] - rows[-1][0]).total_seconds() / 60
        else:
            left.append(p)
    todo = left
    if not todo:
        break
if not listed_done:
    print(f"Picks with a Polymarket quote found: {len([p for p in listed if 'bid' in p])}")

# ---------- results ----------
groups = defaultdict(lambda: {"n": 0, "won": 0, "pnl": 0.0, "paid": 0.0})


def add(name, p):
    g = groups[name]
    g["n"] += 1
    g["won"] += p["result"] == "won"
    g["pnl"] += p["pnl_dollars"] or 0


for p in picks:
    if not p["tok"]:
        v = "not listed"
    elif "bid" not in p:
        v = "no quote found"
    else:
        poly = price_for({"bid": p["bid"], "ask": p["ask"]}, p["side"], MAX_SPREAD)
        if p.get("age_min", 0) > 180:   # no trade in the 3 hours before the pick
            poly = None
        p["poly"] = poly
        v = "barely trading" if poly is None else ("higher" if poly > p["price"] else "same or lower")
        if poly is not None:
            add(f"higher by 3c+ ({p['side']})" if poly >= p["price"] + 0.03 else
                f"within 3c or lower ({p['side']})", p)
    add(v, p)
    add(f"{v} / {p['side'].upper()}", p)

print("\nRESULTS (practice result after Kalshi's fee, as graded by the app)")
for name in sorted(groups):
    g = groups[name]
    print(f"  {name:32s} won {g['won']:3d} of {g['n']:3d} ({g['won'] / g['n'] * 100:4.0f}%)  {g['pnl']:+8.2f}")
diffs = [p["poly"] - p["price"] for p in picks if p.get("poly") is not None]
if diffs:
    diffs.sort()
    print(f"\nPolymarket minus Kalshi, cents: median {diffs[len(diffs) // 2] * 100:+.1f}, "
          f"low {diffs[0] * 100:+.0f}, high {diffs[-1] * 100:+.0f}, n {len(diffs)}")
ages = sorted(p["age_min"] for p in picks if "age_min" in p)
if ages:
    print(f"Quote age at the pick, minutes: median {ages[len(ages) // 2]:.0f}, max {ages[-1]:.0f}")
