"""Temporary read-only probe 2: where did Kalshi's NHL game markets go? Plus ESPN NFL injuries."""
import json, urllib.request, urllib.parse, collections, re
B = "https://api.elections.kalshi.com/trade-api/v2"
def getu(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 probe"}), timeout=30) as r:
        return json.load(r)
def get(path, **p):
    return getu(B + path + ("?" + urllib.parse.urlencode(p) if p else ""))
def markets(**p):
    out, cur = [], None
    for _ in range(25):
        q = dict(p, limit=200)
        if cur: q["cursor"] = cur
        d = get("/markets", **q); out += d.get("markets") or []; cur = d.get("cursor")
        if not cur: break
    return out
M = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
def dkey(t):
    m = re.search(r"-(\d{2})([A-Z]{3})(\d{2})", t or "")
    return (int(m.group(1)), M.get(m.group(2), 0), int(m.group(3))) if m else (0, 0, 0)
ms = markets(series_ticker="KXNHLGAME")
ev = sorted({m["event_ticker"] for m in ms}, key=dkey)
print("KXNHLGAME all:", len(ms), "markets; newest events:")
for e in ev[-6:]: print("   ", e)
last = [m for m in ms if m["event_ticker"] == ev[-1]][:1]
for m in last: print("    newest market close/status:", m.get("close_time"), m.get("status"), m.get("expected_expiration_time"))
try:
    s = get("/series/KXNHLGAME").get("series") or {}
    print("series KXNHLGAME:", {k: s.get(k) for k in ("title", "frequency", "category", "tags", "settlement_sources")})
except Exception as e: print("series err", e)
d = get("/series", category="Sports")
ss = [x for x in d.get("series") or [] if "NHL" in x.get("ticker","").upper() or "HOCKEY" in (x.get("title","")).upper() or "NHL" in x.get("title","").upper()]
print("all hockey/NHL series:", len(ss))
for x in sorted(ss, key=lambda x: x["ticker"]):
    try:
        n = len(get("/markets", series_ticker=x["ticker"], status="open", limit=200).get("markets") or [])
    except Exception as e:
        n = f"err {e}"
    if n: print("   OPEN", n, x["ticker"], "|", x.get("title"))
print("(series with 0 open markets not shown)")
for day in ("2026-12-15", "2026-12-16"):
    try:
        s = getu(f"https://api-web.nhle.com/v1/schedule/{day}")
        wk = s.get("gameWeek") or []
        for w in wk[:2]:
            print("NHL.com", w.get("date"), "games:", len(w.get("games") or []),
                  [ (g.get("awayTeam",{}).get("abbrev"), g.get("homeTeam",{}).get("abbrev"), g.get("gameState")) for g in (w.get("games") or [])][:6])
        break
    except Exception as e: print("NHL.com err", e)
try:
    d = getu("https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries")
    teams = d.get("injuries") or []
    n = sum(len(t.get("injuries") or []) for t in teams)
    dates = sorted(i.get("date") or "" for t in teams for i in t.get("injuries") or [])
    st = collections.Counter(i.get("status") for t in teams for i in t.get("injuries") or [])
    print("ESPN NFL injuries:", len(teams), "teams,", n, "entries, newest", dates[-3:], "oldest", dates[:2], dict(st))
    print("  per team:", sorted(len(t.get("injuries") or []) for t in teams))
except Exception as e: print("ESPN NFL err", e)
