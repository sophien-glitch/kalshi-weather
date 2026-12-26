"""Temporary: Kalshi's PUBLIC past prices for finished markets (no key, no account)."""
import requests, json, time, gzip, base64, re, sys, threading, datetime as dt
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
B="https://api.elections.kalshi.com/trade-api/v2"; S=requests.Session(); ET=ZoneInfo("America/New_York"); T0=time.time(); LIM=time.time
lock=threading.Lock(); nxt=[0.0]
def get(p, **q):
    for a in range(7):
        with lock:
            w=max(0,nxt[0]-time.time()); nxt[0]=max(nxt[0],time.time())+0.11
        time.sleep(w)
        try: r=S.get(B+p,params=q,timeout=40)
        except Exception: time.sleep(1+a); continue
        if r.status_code==200: return r.json()
        if r.status_code in (429,500,502,503,504): time.sleep(1.2*(a+1)); continue
        return {"_err":r.status_code,"_t":r.text[:200]}
    return {"_err":"retries"}
MON={m:i+1 for i,m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
def ts(s): return int(dt.datetime.fromisoformat(s.replace("Z","+00:00")).timestamp())
def tday(t):
    m=re.search(r"-(\d{2})([A-Z]{3})(\d{2})",t)
    if m and m.group(2) in MON:
        try: return dt.date(2000+int(m.group(1)),MON[m.group(2)],int(m.group(3)))
        except ValueError: return None
def et(d,h): return int(dt.datetime(d.year,d.month,d.day,h,tzinfo=ET).timestamp())
def run(series, times, cap=3000, budget=1500):
    """times(market)-> list of (tag, unix time). Only fixed clock times, known in advance."""
    mk=[];cnt={}
    def lst(s):
        out=[];cur=None
        while len(out)<cap:
            d=get("/markets",series_ticker=s,status="settled",limit=1000,min_settled_ts=1794700800,**({"cursor":cur} if cur else {}))
            if d.get("_err"): print("ERR",s,d); break
            out+=d.get("markets") or []; cur=d.get("cursor")
            if not cur: break
        return s,out[:cap]
    with ThreadPoolExecutor(6) as ex:
        for s,o in ex.map(lst,series): cnt[s]=len(o); mk+=[(s,m) for m in o]
    print("MARKETS",json.dumps(cnt),round(time.time()-T0))
    by=defaultdict(list); info={}
    for s,m in mk:
        if m.get("result") not in ("yes","no"): continue
        t=m["ticker"]; o,c=ts(m["open_time"]),ts(m["close_time"]); info[t]=[s,m.get("event_ticker"),m["result"],o,c,m.get("volume_fp") or m.get("volume"),m.get("floor_strike"),m.get("cap_strike"),(m.get("yes_sub_title") or "")[:40]]
        for tag,x in times(s,m,o,c):
            if o+1800<x<c: by[x].append((t,tag))
    jobs=[]
    for x,l in by.items():
        for i in range(0,len(l),90): jobs.append((x,l[i:i+90]))
    print("JOBS",len(jobs),sum(len(l) for _,l in jobs))
    P=[];raw=[0]
    def one(j):
        x,l=j
        if time.time()-T0>budget: return []
        d=get("/markets/candlesticks",market_tickers=",".join(t for t,_ in l),start_ts=x-3600,end_ts=x,period_interval=60,include_latest_before_start="true")
        if d.get("_err"):
            if raw[0]<3: print("CERR",d); raw[0]+=1
            return []
        tg=dict(l);r=[]
        for m in d.get("markets") or []:
            cs=m.get("candlesticks") or []
            if not cs: continue
            k=cs[-1]
            if raw[0]==0: raw[0]=9; print("RAW",json.dumps(k)[:600])
            f=lambda a:(k.get(a) or {}).get("close_dollars")
            t=m.get("market_ticker") or m.get("ticker")
            r.append([t,tg.get(t),x,f("yes_bid"),f("yes_ask"),k.get("open_interest_fp"),k.get("end_period_ts")])
        return r
    with ThreadPoolExecutor(8) as ex:
        for r in ex.map(one,jobs): P+=r
    print("PRICES",len(P),round(time.time()-T0))
    b=base64.b64encode(gzip.compress(json.dumps({"info":info,"p":P}).encode(),9)).decode(); print("SIZE",len(b))
    for i in range(0,len(b),30000): print("DAT "+b[i:i+30000])
    print("END")
def daily(s,m,o,c):
    d=tday(m["ticker"]); r=[]
    if d: r+=[("noon the day before",et(d-dt.timedelta(1),12)),("9 AM that day",et(d,9)),("noon 4 days before",et(d-dt.timedelta(4),12))]
    else:
        q=dt.datetime.fromtimestamp(o,ET).date(); r+=[("noon, day after opening",et(q+dt.timedelta(1),12)),("noon, 4 days after opening",et(q+dt.timedelta(4),12))]
    return r
def gamed(s,m,o,c):
    d=tday(m["ticker"]); return [("11 AM ET game day",et(d,11))] if d else []
def clock(s,m,o,c): return [("1 hour before close",c-3600),("4 hours before close",c-14400)] if dt.datetime.fromtimestamp(c,ET).hour in (10,12,16,17) else []
