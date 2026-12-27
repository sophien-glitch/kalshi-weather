"""Read-only: page as of the last update, what the saved data covers, and what each planned test would have done."""
import sys, os, json, hashlib, contextlib, io, statistics as st, time, traceback, concurrent.futures as cf
from collections import defaultdict
from datetime import datetime, timedelta, timezone
out = sys.argv[1]
sys.path.insert(0, os.getcwd())
from kweather.config import load_config, user_agent
from kweather.storage import DB
from kweather.fees import fee_per_contract
cfg = load_config()
db = DB("data/weather.db")
def sect(f):
    print("\n=====", f.__name__)
    try: f()
    except Exception: traceback.print_exc(file=sys.stdout)
def page():
    from kweather.digest import write_digest
    with contextlib.redirect_stdout(io.StringIO()):
        write_digest(db, cfg, os.path.join(out, "page.html"))
    print("last run", db.q("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1")[0][0])
def ts(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
def q(v, qs=(.1,.25,.5,.75,.9)):
    v = sorted(x for x in v if x is not None)
    return {"n": len(v), **{str(p): round(v[int(p*(len(v)-1))], 3) for p in qs}} if v else {}
P = []
def picks():
    rows = db.q("""SELECT p.*, s.start, w.limit_price, w.filled_any, w.filled_through FROM picks p LEFT JOIN market_starts s ON s.ticker=p.ticker
                   LEFT JOIN waiting_practice w ON w.pick_id=p.id WHERE p.price IS NOT NULL AND p.category!='combo'""")
    miss = defaultdict(int)
    for r in rows:
        r = dict(r)
        first = db.q("SELECT side, price, contracts_available c, prob, ev_cents FROM evaluations WHERE ticker=? AND run_id=?", (r["ticker"], r["run_id"]))
        d = {x["side"]: dict(x) for x in first}
        o = d.get("no" if r["side"]=="yes" else "yes")
        me = d.get(r["side"])
        r["ask"] = r["price"]; r["bid"] = round(1-o["price"],4) if o and o["price"] else r.get("sell_price")
        r["ask_size"] = r["contracts_available"]; r["bid_size"] = o["c"] if o else None
        if o is None: miss[(r["category"], "no other side")] += 1
        if me is None: miss[(r["category"], "no own row")] += 1
        # last reading before the start
        r["last"] = None
        if r["start"]:
            s = ts(r["start"]).astimezone(timezone.utc).isoformat(timespec="seconds")
            l = db.q("""SELECT evaluated_at, run_id FROM evaluations WHERE ticker=? AND price IS NOT NULL AND evaluated_at<? ORDER BY evaluated_at DESC LIMIT 1""", (r["ticker"], s))
            if l:
                e = {x["side"]: x["price"] for x in db.q("SELECT side, price FROM evaluations WHERE ticker=? AND run_id=?", (r["ticker"], l[0]["run_id"]))}
                if e.get("yes") and e.get("no"):
                    y = (e["yes"] + 1 - e["no"]) / 2
                    r["last"] = y if r["side"]=="yes" else 1-y
                    r["last_gap_min"] = (ts(r["start"])-ts(l[0]["evaluated_at"])).total_seconds()/60
        P.append(r)
    print("picks", len(P), "missing", dict(miss))
    big = [r for r in P if r["ev_cents"]>=4]
    for nm, g in (("all", P), ("4c+", big), ("4c+ props", [r for r in big if r["category"]=="props"])):
        print(nm, len(g), "spread", q([r["ask"]-r["bid"] for r in g if r["bid"] is not None]), "ask size", q([r["ask_size"] for r in g]), "bid size", q([r["bid_size"] for r in g]), "last reading min before start", q([r.get("last_gap_min") for r in g]))
def day(r): return (ts(r["created_at"])-timedelta(hours=5)).date().isoformat()
def clus(xs):   # [(value, cluster)] -> n, mean, clustered se, sd
    n = len(xs)
    if n < 3: return {"n": n}
    m = sum(x for x,_ in xs)/n; g = defaultdict(float)
    for x,c in xs: g[c] += x-m
    return {"n": n, "mean": round(m*100,3), "se": round(100*(sum(v*v for v in g.values()))**.5/n,3), "sd": round(100*st.pstdev([x for x,_ in xs]),2), "clusters": len(g), "sum$": round(sum(x for x,_ in xs),2)}
def controls():
    rate = .07; pool_n = []; res = defaultdict(list); byday = defaultdict(int); bycat = defaultdict(int)
    for r in P:
        if r["category"]=="weather" or not r["start"] or r["last"] is None: continue
        ser = r["ticker"].split("-")[0]
        cand = db.q("""SELECT ticker, event_ticker, side, price, contracts_available c, ev_cents FROM evaluations WHERE run_id=? AND category=? AND side=? AND ticker LIKE ? AND price BETWEEN ? AND ?""",
                    (r["run_id"], r["category"], r["side"], ser+"-%", r["price"]-.0301, r["price"]+.0301))
        pl = lambda t: t.rsplit("-",1)[0]
        cand = [dict(c) for c in cand if pl(c["ticker"])!=pl(r["ticker"]) and c["event_ticker"]!=r["event_ticker"] or (pl(c["ticker"])!=pl(r["ticker"]) and r["category"]=="props")]
        big = r["ev_cents"]>=4
        if big: pool_n.append(len(cand))
        fee = fee_per_contract(r["price"],1,rate); fee10 = fee_per_contract(r["price"],10,rate)
        c = None
        for x in sorted(cand, key=lambda x: hashlib.sha256(f"{r['id']}|{x['ticker']}".encode()).hexdigest()):
            s = db.q("SELECT start FROM market_starts WHERE ticker=?", (x["ticker"],))
            if not s: continue
            u = ts(s[0]["start"]).astimezone(timezone.utc).isoformat(timespec="seconds")
            if u <= r["created_at"]: continue
            l = db.q("SELECT run_id FROM evaluations WHERE ticker=? AND price IS NOT NULL AND evaluated_at<? ORDER BY evaluated_at DESC LIMIT 1", (x["ticker"], u))
            if not l: continue
            e = {y["side"]: y["price"] for y in db.q("SELECT side, price FROM evaluations WHERE ticker=? AND run_id=?", (x["ticker"], l[0]["run_id"]))}
            if not (e.get("yes") and e.get("no")): continue
            y = (e["yes"]+1-e["no"])/2
            x["last"] = y if r["side"]=="yes" else 1-y; c = x; break
        g = r["event_ticker"].split("-")[-1]
        grp = "4c+" if big else "<4c"
        won = {"won":1,"lost":0}.get(r["result"])
        nowv = r["last"]-r["price"]-fee10
        res[grp,"now value"].append((nowv,g))
        if won is not None: res[grp,"now settled"].append((won-r["price"]-fee10,g))
        if r["filled_any"] is not None:
            L = r["limit_price"]
            for k,f in (("easy",r["filled_any"]),("strict",r["filled_through"])):
                res[grp,f"post {k} filled share"].append((float(f),g))
                res[grp,f"post {k} value, unfilled 0"].append(((r["last"]-L) if f else 0.0,g))
                res[grp,f"post {k} minus now value"].append((((r["last"]-L) if f else 0.0)-nowv,g))
                if f: res[grp,f"post {k} value per fill"].append((r["last"]-L,g))
                if won is not None:
                    res[grp,f"post {k} settled, unfilled 0"].append(((won-L) if f else 0.0,g))
                    if f: res[grp,f"post {k} settled per fill"].append((won-L,g))
        if c:
            cv = c["last"]-c["price"]-fee_per_contract(c["price"],10,rate)
            res[grp,"random now value"].append((cv,g)); res[grp,"pick minus random value"].append((nowv-cv,g))
            z = db.q("SELECT result FROM settlements WHERE ticker=?", (c["ticker"],))
            if z and z[0]["result"] in ("yes","no"):
                res[grp,"random now settled"].append(((1.0 if z[0]["result"]==r["side"] else 0.0)-c["price"]-fee_per_contract(c["price"],10,rate),g))
        else: res[grp,"no random match"].append((1.0,g))
        if big: byday[day(r)] += 1
    print("pool size for a 4c+ pick", q(pool_n), "none", sum(1 for x in pool_n if x==0))
    for k in sorted(res): print(k, clus(res[k]))
def pace():
    d = defaultdict(lambda: defaultdict(int))
    for r in P:
        if r["ev_cents"]>=4: d[day(r)][r["category"]] += 1
    for k in sorted(d)[-20:]: print(k, dict(d[k]))
    # first time any market is claimed at 4c+ though the pick began lower
    for r in db.q("""SELECT substr(evaluated_at,1,10) d, category, COUNT(DISTINCT ticker||side) n FROM evaluations WHERE flagged>0 AND ev_cents>=4 AND evaluated_at>='2026-12-18' GROUP BY 1,2"""): print("flagged at 4c+ in any update", tuple(r))
    for r in db.q("""SELECT substr(evaluated_at,1,10) d, category, COUNT(*) n, COUNT(DISTINCT ticker) t FROM evaluations WHERE evaluated_at>='2026-12-22' GROUP BY 1,2"""): print("priced", tuple(r))
def college():
    for r in db.q("""SELECT series, market_date, COUNT(DISTINCT event_ticker) games, COUNT(*) rows_, COUNT(DISTINCT run_id) runs, AVG(yes_ask-yes_bid) sp, AVG(yes_ask_size) sz FROM market_snapshots WHERE category='sports' AND market_date>='2026-12-10' GROUP BY 1,2 ORDER BY 1,2"""): print(tuple(round(x,3) if isinstance(x,float) else x for x in r))
def tables():
    for r in db.q("SELECT name FROM sqlite_master WHERE type='table'"):
        n = db.q(f"SELECT COUNT(*) FROM \"{r[0]}\"")[0][0]; print(r[0], n)
    print("db MB", os.path.getsize("data/weather.db")/1e6)
    print("bets", {k:v for k,v in enumerate([])})
    for r in db.q("SELECT status, followed_pick, kind, COUNT(*) n, ROUND(SUM(pnl),2) p, ROUND(SUM(price*contracts),2) c, ROUND(SUM(fees),2) f FROM bet_results GROUP BY 1,2,3"): print(tuple(r))
    for r in db.q("SELECT * FROM unfilled_orders LIMIT 20"): print("unfilled", tuple(r))
    for r in db.q("SELECT * FROM waiting_orders LIMIT 20"): print("waiting", tuple(r))
for f in (page, picks, controls, pace, college, tables): sect(f)

# ---------- public Kalshi: college winners, an order posted 1 hour before the start ----------
from kweather.http import Http
from kweather.sources.kalshi import KalshiClient
K = KalshiClient(Http(user_agent(cfg)), cfg["kalshi"]["base_urls"])
SER = ["KXNCAAMBGAME", "KXNCAAWBGAME", "KXNCAAFGAME"]
def books():
    for s in SER:
        ms = K.open_markets(s); print(s, "open markets", len(ms))
        if ms:
            m = ms[0]; print("fields", sorted(m)); print({k: m.get(k) for k in m if "time" in k or "size" in k or "date" in k})
        t0 = time.time(); b = K.orderbooks([m["ticker"] for m in ms[:200]]); print("books", len(b), "in", round(time.time()-t0,2), "s")
        for t in list(b)[:2]: print(json.dumps(b[t])[:900])
    print("fee types", {s: {k: K.series(s).get(k) for k in ("fee_type","fee_multiplier","category")} for s in SER})
def college_post():
    ms = []
    for s in SER:
        cur = None
        for _ in range(12):
            p = {"series_ticker": s, "status": "settled", "limit": 1000, "min_close_ts": int(datetime(2026,12,11,5,tzinfo=timezone.utc).timestamp())}
            if cur: p["cursor"] = cur
            d = K._get("/markets", p); ms += d.get("markets") or []; cur = d.get("cursor")
            if not cur: break
    print("settled markets", len(ms))
    def one(m):
        try:
            time.sleep(.05)
            start = m.get("occurrence_datetime") or None
            e = ts(m.get("expected_expiration_time") or m["close_time"]); s = e - timedelta(hours=3)
            if start: s2 = ts(start)
            else: s2 = None
            t0 = int(s.timestamp())-3600; t1 = int(s.timestamp())
            ser = m["ticker"].split("-")[0]
            c = K._get(f"/series/{ser}/markets/{m['ticker']}/candlesticks", {"start_ts": t0-1800, "end_ts": t1, "period_interval": 1}).get("candlesticks") or []
            def at(t):
                x = [k for k in c if k["end_period_ts"]<=t]
                if not x: return None
                k = x[-1]; g = lambda a: float(k[a].get("close_dollars") or 0)
                return g("yes_bid"), g("yes_ask"), t-k["end_period_ts"]
            a, b = at(t0), at(t1)
            if not a or not b: return None
            tr = []; cur = None
            for _ in range(5):
                p = {"ticker": m["ticker"], "min_ts": t0, "max_ts": t1, "limit": 1000}
                if cur: p["cursor"] = cur
                d = K._get("/markets/trades", p); tr += d.get("trades") or []; cur = d.get("cursor")
                if not cur: break
            return {"t": m["ticker"], "r": m.get("result"), "a": a, "b": b, "s": s.isoformat(), "s2": s2 and s2.isoformat(),
                    "tr": [(float(x["yes_price_dollars"]), float(x["count_fp"]), x.get("taker_outcome_side") or x.get("taker_side"), x["created_time"]) for x in tr]}
        except Exception as e: return {"err": str(e)[:120]}
    t0 = time.time(); R = []
    with cf.ThreadPoolExecutor(6) as ex:
        for x in ex.map(one, ms):
            if x: R.append(x)
            if time.time()-t0 > 1500: break
    print("read", len(R), "errors", sum("err" in x for x in R), [x["err"] for x in R if "err" in x][:3], "secs", round(time.time()-t0))
    json.dump(R, open(os.path.join(out, "college.json"), "w"))
for f in (books, college_post): sect(f)
