from pastprice import *
def run2(series, times, cap, budget=500):
    """Archive: finished markets before Kalshi's live window. One price read per market and fixed clock time."""
    mk=[];cnt={}
    def lst(s):
        out=[];cur=None
        while len(out)<cap:
            d=get("/historical/markets",series_ticker=s,limit=1000,**({"cursor":cur} if cur else {}))
            if d.get("_err"): print("ERR",s,d); break
            out+=d.get("markets") or []; cur=d.get("cursor")
            if not cur: break
        return s,out
    with ThreadPoolExecutor(4) as ex:
        for s,o in ex.map(lst,series):
            o=[m for m in o if m.get("result") in ("yes","no") and m.get("open_time","")>="2025-09"]; cnt[s]=[len(o),min([m["open_time"][:10] for m in o] or [""])]
            ev=defaultdict(list)
            for m in o: ev[m.get("event_ticker")].append(m)
            keep=[];
            for e in sorted(ev,key=lambda e:max(m["close_time"] for m in ev[e]),reverse=True):
                if len(keep)>=cap: break
                keep+=ev[e]
            mk+=[(s,m) for m in keep]
    print("MARKETS",json.dumps(cnt),round(time.time()-T0)); info={};jobs=[]
    for s,m in mk:
        t=m["ticker"];o,c=ts(m["open_time"]),ts(m["close_time"]); info[t]=[s,m.get("event_ticker"),m["result"],o,c,m.get("volume_fp") or m.get("volume"),m.get("floor_strike"),m.get("cap_strike"),(m.get("yes_sub_title") or "")[:40]]
        x=[(tag,z) for tag,z in times(s,m,o,c) if o+1800<z<c]
        if x: jobs.append((t,x))
    print("JOBS",len(jobs));raw=[0];P=[]
    def one(j):
        t,x=j;r=[]
        if time.time()-T0>budget: return r
        a,b=min(z for _,z in x)-86400,max(z for _,z in x)
        d=get(f"/historical/markets/{t}/candlesticks",start_ts=a,end_ts=b,period_interval=60)
        if d.get("_err"):
            if raw[0]<3: print("CERR",d); raw[0]+=1
            return r
        cs=d.get("candlesticks") or []
        if cs and raw[0]==0: raw[0]=9; print("RAW",json.dumps(cs[-1])[:500])
        def f(k,s):
            v=k.get(s) or {}; return v.get("close_dollars") if v.get("close_dollars") is not None else v.get("close")
        for tag,z in x:
            k=[c for c in cs if c["end_period_ts"]<=z]
            if k: r.append([t,tag,z,f(k[-1],"yes_bid"),f(k[-1],"yes_ask"),k[-1].get("open_interest_fp"),k[-1]["end_period_ts"]])
        return r
    with ThreadPoolExecutor(8) as ex:
        for r in ex.map(one,jobs): P+=r
    print("PRICES",len(P),round(time.time()-T0))
    b=base64.b64encode(gzip.compress(json.dumps({"info":info,"p":P}).encode(),9)).decode(); print("SIZE",len(b))
    for i in range(0,len(b),30000): print("DAT "+b[i:i+30000])
    print("END")
def closes(s,m,o,c): return [("1 hour before close",c-3600),("4 hours before close",c-14400)] if dt.datetime.fromtimestamp(c,ET).hour in (13,16,17) else []
