"""Read-only: the refund-day rule replayed on saved prices, and combo markups by number of picks."""
import sys, os, statistics as st, math, traceback
sys.path.insert(0, os.getcwd())
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from kweather.storage import DB
from zoneinfo import ZoneInfo
db = DB("data/weather.db"); ET = ZoneInfo("America/New_York")
ts = lambda s: (lambda t: t if t.tzinfo else t.replace(tzinfo=timezone.utc))(datetime.fromisoformat(str(s).replace("Z", "+00:00")))
runs = [(r["id"], ts(r["started_at"]).astimezone(ET)) for r in db.q("SELECT id, started_at FROM runs ORDER BY id")]
mk = defaultdict(list)
for r in db.q("""SELECT substr(checked_at,1,10) d, ticker, legs, same_game, legs_prob p, yes_ask a, MIN(checked_at) FROM combo_checks WHERE legs>=5 AND legs_prob>0.1 AND yes_ask>0 AND yes_ask<.99 GROUP BY ticker"""):
    mk[r["d"], r["same_game"]].append(r["a"]/r["p"]); mk["all", r["same_game"], min(r["legs"],7)].append(r["a"]/r["p"])
for k in sorted(mk, key=str): print("markup", k, len(mk[k]), round(st.median(mk[k]),3))
def cand(rid, day, lo, hi, now):
    ev = defaultdict(dict)
    for e in db.q("SELECT ticker, event_ticker, side, price, contracts_available c, label, category, prob FROM evaluations WHERE run_id=? AND market_date=? AND category IN ('props','sports')", (rid, day)): ev[e["ticker"]][e["side"]] = dict(e)
    out = []
    for t, d in ev.items():
        if len(d) < 2 or not d["yes"]["price"] or not d["no"]["price"]: continue
        s = db.q("SELECT start FROM market_starts WHERE ticker=?", (t,))
        if not s or ts(s[0]["start"]) < now + timedelta(minutes=30) or ts(s[0]["start"]).astimezone(ET).date().isoformat() != day: continue
        if d["yes"]["price"] + d["no"]["price"] - 1 > .031: continue
        for side in ("yes", "no"):
            o = "no" if side == "yes" else "yes"
            mid = (d[side]["price"] + 1 - d[o]["price"]) / 2
            if lo <= mid <= hi and (d[side]["c"] or 0) >= 20:
                out.append((abs(mid-.8), t, side, round(mid,4), d[side]["event_ticker"].split("-",1)[1], t.rsplit("-",1)[0].split("-",1)[1] if d[side]["category"]=="props" else t, d[side]["label"], d[side]["price"]))
    return sorted(out)
tot = defaultdict(int); T = []
for n in range(36):
    D = datetime(2026,11,21,tzinfo=ET).date() + timedelta(days=n); day = D.isoformat()
    rr = [(i,t) for i,t in runs if t.date()==D and t.hour>=9]
    if not rr: print(day, "no update"); continue
    rid, now = rr[0]
    c = cand(rid, day, .75, .85, now)
    if not c and len(rr)>3: rid, now = rr[3]; c = cand(rid, day, .75, .85, now)
    used = set()
    for k in range(5):
        legs, games, players = [], defaultdict(int), set()
        ng = len({x[4] for x in c if x[5] not in used})
        cap = 1 if ng >= 5 else 2
        for x in c:
            if x[5] in used or x[5] in players or games[x[4]] >= cap: continue
            legs.append(x); games[x[4]] += 1; players.add(x[5])
            if len(legs) == 5: break
        if len(legs) < 5 or len(games) < 3:
            if k == 0: print(day, now.strftime("%H:%M"), "candidates", len(c), "games", ng, "no combo")
            break
        used |= players
        res = []
        for x in legs:
            q = db.q("SELECT result FROM settlements WHERE ticker=?", (x[1],)); r = q[0]["result"] if q else None
            res.append(None if r not in ("yes","no") else r == x[2])
        f = math.prod(x[3] for x in legs); miss = None if None in res else sum(not z for z in res)
        T.append((day, k, f, miss)); tot[k==0, miss] += 1
        if k == 0 or day == "2026-12-25":
            print(day, now.strftime("%H:%M"), "combo", k, "games", len(games), "fair", round(f,3), "misses", miss, [(x[6][:46], x[2], x[3], x[7], r) for x, r in zip(legs, res)] if day in ("2026-12-25","2026-12-26") else "")
print(dict((str(k),v) for k,v in tot.items()))
for nm, S in (("first of day", [x for x in T if x[1]==0]), ("up to five a day", T)):
    S = [x for x in S if x[3] is not None]
    for m in (1.0, 1.05, 1.1, 1.15):
        for cr in (0, .5, 1):
            v = []
            for d,k,f,ms in S:
                p = f*m; fee = .07*p*(1-p)
                v.append(((1/p if ms==0 else 0) + (cr if ms==1 else 0) - 1 - fee/p))
            print(nm, len(v), "markup", m, "credit", cr, "per $10", round(10*st.mean(v),2), "se", round(10*st.pstdev(v)/len(v)**.5,2))
