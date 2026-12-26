"""Temporary: Kalshi's PUBLIC catalog only (no key, no account). Prints public market data."""
import requests, json, time, gzip, base64, collections, statistics as st
B="https://api.elections.kalshi.com/trade-api/v2"; S=requests.Session()
def get(p, **q):
    for a in range(6):
        r=S.get(B+p,params=q,timeout=40)
        if r.status_code==200: return r.json()
        if r.status_code in (429,500,502,503,504): time.sleep(1.5*(a+1)); continue
        return {"_err":r.status_code,"_t":r.text[:200]}
    return {"_err":"retries"}
out={}
ser=get("/series").get("series") or []
out["series"]=[{k:s.get(k) for k in ("ticker","title","category","tags","fee_type","fee_multiplier","frequency","contract_url")} for s in ser]
ev=[];cur=None
for i in range(200):
    d=get("/events",status="open",with_nested_markets="true",limit=200,**({"cursor":cur} if cur else {}))
    ev+=d.get("events") or []; cur=d.get("cursor")
    if not cur: break
rows=[]
def f(m,k):
    for kk in (k+"_dollars",k+"_fp",k):
        if m.get(kk) not in (None,""):
            try: return float(m[kk])
            except: pass
for e in ev:
    for m in e.get("markets") or []:
        rows.append([e.get("series_ticker"),e.get("category"),m.get("ticker"),f(m,"yes_bid"),f(m,"yes_ask"),f(m,"yes_bid_size"),f(m,"yes_ask_size"),f(m,"volume"),f(m,"volume_24h"),f(m,"open_interest"),m.get("close_time"),m.get("expected_expiration_time")])
out["open"]=rows; out["nevents"]=len(ev)
smp={}
for s in ("KXHIGHNY","KXLOWTNYC","KXNBASPREAD","KXNBATOTAL","KXNFLSPREAD","KXNHLGAME","KXBTCD","KXINXU","KXATPMATCH","KXEPLGAME","KXRT","KXTRUMPMENTION","KXNBAPTS"):
    d=get("/markets",series_ticker=s,status="settled",limit=2); smp[s]=d
out["samples"]=smp
out["cut"]=get("/historical/cutoff")
out["ex"]=get("/exchange/schedule")
b=base64.b64encode(gzip.compress(json.dumps(out).encode(),9)).decode()
print("SIZE",len(b),len(ev),len(rows),len(ser))
for i in range(0,len(b),8000): print("DAT "+b[i:i+8000])
print("END")
