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
def day(r): return (ts(r["created_at"])-timedelta(hours=5)).date().isoformat()
def clus(xs):
    n=len(xs)
    if n<2: return {"n":n,"sum":round(sum(x for x,_ in xs),2)}
    m=sum(x for x,_ in xs)/n; g=defaultdict(float)
    for x,c in xs: g[c]+=x-m
    se=(sum(v*v for v in g.values()))**.5
    return {"n":n,"sum":round(sum(x for x,_ in xs),2),"give":round(2*se,2),"c":round(100*m,2)}
def last(t, side):
    s=db.q("SELECT start FROM market_starts WHERE ticker=?",(t,))
    if not s: return None
    u=ts(s[0]["start"]).astimezone(timezone.utc).isoformat(timespec="seconds")
    l=db.q("SELECT run_id FROM evaluations WHERE ticker=? AND price IS NOT NULL AND evaluated_at<? ORDER BY evaluated_at DESC LIMIT 1",(t,u))
    if not l: return None
    e={y["side"]:y["price"] for y in db.q("SELECT side, price FROM evaluations WHERE ticker=? AND run_id=?",(t,l[0]["run_id"]))}
    if not (e.get("yes") and e.get("no")): return None
    y=(e["yes"]+1-e["no"])/2
    return u, (y if side=="yes" else 1-y)
def replay():
    F=lambda p:fee_per_contract(p,10,.07); pl=lambda t:t.rsplit("-",1)[0]
    S=[]; skip=defaultdict(int)
    for r in P:
        if r["filled_any"] is None: continue
        if r["result"] not in ("won","lost"): skip["no result"]+=1; continue
        if r["last"] is None: skip["no last price"]+=1; continue
        ser=r["ticker"].split("-")[0]; pick=None
        cand=[dict(c) for c in db.q("SELECT ticker, price FROM evaluations WHERE run_id=? AND category=? AND side=? AND ticker LIKE ? AND price BETWEEN ? AND ?",(r["run_id"],r["category"],r["side"],ser+"-%",r["price"]-.0301,r["price"]+.0301)) if pl(c["ticker"])!=pl(r["ticker"])]
        for x in sorted(cand,key=lambda x:hashlib.sha256(f"{r['id']}|{x['ticker']}".encode()).hexdigest()):
            z=db.q("SELECT result FROM settlements WHERE ticker=?",(x["ticker"],)); l=last(x["ticker"],r["side"])
            if not l or l[0]<=r["created_at"] or not z or z[0]["result"] not in ("yes","no"): continue
            pick=dict(x,won=1.0 if z[0]["result"]==r["side"] else 0.0,last=l[1]); break
        if not pick: skip["no random"]+=1; continue
        w=1.0 if r["result"]=="won" else 0.0; g=r["event_ticker"].split("-")[-1]
        S.append(dict(g=g,e=r["ev_cents"],p=r["price"],lg="NBA" if r["ticker"].startswith("KXNBA") else "NFL",d=r["market_date"],
          now=w-r["price"]-F(r["price"]),post=(w-r["limit_price"]) if r["filled_through"] else 0.0,easy=(w-r["limit_price"]) if r["filled_any"] else 0.0,
          rnd=pick["won"]-pick["price"]-F(pick["price"]),fs=r["filled_through"],fe=r["filled_any"],
          vnow=r["last"]-r["price"]-F(r["price"]),vpost=(r["last"]-r["limit_price"]) if r["filled_through"] else 0.0,vrnd=pick["last"]-pick["price"]-F(pick["price"])))
    print("set",len(S),dict(skip),min(x["d"] for x in S),max(x["d"] for x in S))
    def row(nm,T):
        if not T: return
        print(nm,"n",len(T),"strict filled",sum(x["fs"] for x in T),"easy filled",sum(x["fe"] for x in T))
        for k in ("now","post","easy","rnd","vnow","vpost","vrnd"): print("    ",k,clus([(x[k],x["g"]) for x in T]))
        print("     v now-rnd",clus([(x["vnow"]-x["vrnd"],x["g"]) for x in T]),"v post-now",clus([(x["vpost"]-x["vnow"],x["g"]) for x in T]))
        u=[x for x in T if not x["fs"]]; print("     unfilled",len(u),"would have made buying now",round(sum(x["now"] for x in u),2))
    B=[x for x in S if x["e"]>=4]
    row("4c+",B); row("under 4c",[x for x in S if x["e"]<4])
    for lg in ("NBA","NFL"): row("4c+ "+lg,[x for x in B if x["lg"]==lg])
    for a,b in ((-9,2),(2,4),(4,6),(6,99)): row(f"claim {a} {b}",[x for x in S if a<=x["e"]<b])
    for a,b in ((0,.495),(.495,.695),(.695,.845),(.845,1)): row(f"4c+ price {a} {b}",[x for x in B if a<=x["p"]<b])
def realsplit():
    rows=[dict(r) for r in db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')")]
    ev={}
    for r in db.q("SELECT ticker, side, ev_cents FROM picks"): ev[r["ticker"],r["side"]]=r["ev_cents"]
    d=defaultdict(lambda:[0,0.0])
    for r in rows:
        if not r["followed_pick"]: k="own"
        else:
            h,_,t=r["ticker"].partition("-"); e=ev.get((r["ticker"],r["side"]))
            if e is None and h.endswith("PROT"): e=ev.get((h[:-4]+"-"+t,r["side"]))
            k="?" if e is None else "<2" if e<2 else "2-4" if e<4 else "4-6" if e<6 else "6+"
        d[k][0]+=1; d[k][1]+=r["pnl"] or 0
    for k in sorted(d): print(k,d[k][0],round(d[k][1],2))
    print("sum",sum(v[0] for v in d.values()),round(sum(v[1] for v in d.values()),2))
def lead():
    # how long before the start each 4c+ pick is made, and trades per market
    print(q([(ts(r["start"])-ts(r["created_at"])).total_seconds()/3600 for r in P if r["start"] and r["ev_cents"]>=4 and r["created_at"]>="2026-12-12"]))
for f in (picks, replay, realsplit, lead): sect(f)
