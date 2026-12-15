"""Temporary read-only probe: what NHL game markets does Kalshi list right now?"""
import json, urllib.request, urllib.parse, collections
B = "https://api.elections.kalshi.com/trade-api/v2"
def get(path, **p):
    u = B + path + ("?" + urllib.parse.urlencode(p) if p else "")
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "probe"}), timeout=30) as r:
        return json.load(r)
def markets(**p):
    out, cur = [], None
    for _ in range(20):
        q = dict(p, limit=200)
        if cur: q["cursor"] = cur
        d = get("/markets", **q); out += d.get("markets") or []; cur = d.get("cursor")
        if not cur: break
    return out
for s in ["KXNHLGAME", "KXNBAGAME"]:
    for st in ["open", None]:
        try:
            ms = markets(series_ticker=s, **({"status": st} if st else {}))
        except Exception as e:
            print(s, st, "ERROR", e); continue
        ev = collections.Counter(m.get("event_ticker") for m in ms)
        stat = collections.Counter(m.get("status") for m in ms)
        print(f"{s} status={st}: {len(ms)} markets, {len(ev)} events, statuses {dict(stat)}")
        for e in sorted(ev)[-8:]: print("   ", e)
try:
    d = get("/events", series_ticker="KXNHLGAME", limit=200)
    evs = d.get("events") or []
    print("events KXNHLGAME (no status):", len(evs))
    for e in sorted(evs, key=lambda e: e.get("event_ticker",""))[-8:]:
        print("   ", e.get("event_ticker"), e.get("title"), e.get("sub_title"))
except Exception as e:
    print("events ERROR", e)
try:
    d = get("/series", category="Sports")
    ss = [x for x in d.get("series") or [] if "NHL" in (x.get("ticker","")+x.get("title","")).upper() or "HOCKEY" in x.get("title","").upper()]
    print("hockey series:", len(ss))
    for x in ss[:60]: print("   ", x.get("ticker"), "|", x.get("title"), "|", x.get("frequency"))
except Exception as e:
    print("series ERROR", e)
# Any open market whose event ticker mentions NHL, from the general open list (first 2000)
try:
    ms = markets(status="open")
    hits = collections.Counter(m.get("event_ticker","").split("-")[0] for m in ms if "NHL" in m.get("event_ticker",""))
    print("open markets scanned:", len(ms), "NHL-ish series:", dict(hits))
except Exception as e:
    print("open scan ERROR", e)
