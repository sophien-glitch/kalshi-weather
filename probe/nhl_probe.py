"""Temporary read-only probe 3: is tonight's NHL slate listed on Kalshi under any name?"""
import json, urllib.request, urllib.parse, time, collections
B = "https://api.elections.kalshi.com/trade-api/v2"
def get(path, **p):
    for a in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(B + path + "?" + urllib.parse.urlencode(p), headers={"User-Agent": "probe"}), timeout=30) as r:
                time.sleep(0.4); return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429: raise
            time.sleep(3 * (a + 1))
    raise RuntimeError("429")
pairs = ["FLABOS", "BOSFLA", "CGYBUF", "BUFCGY", "NYRNJ", "NJNYR", "NYRNJD", "TBPIT", "PITTB", "CARCBJ", "CBJCAR", "LAKDET", "LADET", "DETLA"]
words = ["Boston", "Buffalo", "Pittsburgh", "Columbus", "Detroit", "Devils", "Bruins"]
hits, n, cur, ser = [], 0, None, collections.Counter()
for _ in range(80):
    p = {"status": "open", "limit": 200}
    if cur: p["cursor"] = cur
    d = get("/events", **p)
    for e in d.get("events") or []:
        n += 1
        t, title = e.get("event_ticker", ""), (e.get("title") or "") + " " + (e.get("sub_title") or "")
        if any(x in t for x in pairs) or ("vs" in title and sum(w in title for w in words) >= 1 and e.get("category") == "Sports"):
            hits.append((t, e.get("series_ticker"), title[:70]))
    cur = d.get("cursor")
    if not cur: break
print("open events scanned:", n, "pages done:", not cur)
for h in hits[:40]: print("   ", h)
print("series of hits:", collections.Counter(h[1] for h in hits))
