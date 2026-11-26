"""Temporary probe: what free NHL injury and goalie data GitHub's runners can reach. Prints only."""
import json, re
from datetime import datetime, timedelta, timezone
import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (kalshi-weather probe)"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"


def get(url, **kw):
    try:
        r = S.get(url, timeout=25, **kw)
        print(f"\n### {r.status_code} {url} ({len(r.content)} bytes)")
        return r
    except Exception as e:
        print(f"\n### ERR {url}: {e}")
        return None


def short(x, n=1500):
    print(json.dumps(x, default=str)[:n])


r = get(f"{ESPN}/injuries")
if r is not None and r.ok:
    d = r.json()
    teams = d.get("injuries") or []
    print("teams", len(teams), "items", sum(len(t.get("injuries") or []) for t in teams))
    st = {}
    for t in teams:
        for i in t.get("injuries") or []:
            st[i.get("status")] = st.get(i.get("status"), 0) + 1
    print("statuses", st)
    if teams:
        print("team keys", list(teams[0].keys()))
        it = (teams[0].get("injuries") or [{}])[0]
        print("item keys", list(it.keys()))
        short(it, 2500)
        for t in teams[:3]:
            for i in (t.get("injuries") or [])[:4]:
                print(t.get("displayName"), "|", (i.get("athlete") or {}).get("displayName"), "|",
                      ((i.get("athlete") or {}).get("position") or {}).get("abbreviation"), "|", i.get("status"),
                      "|", i.get("date"), "|", i.get("shortComment"), "|", (i.get("type") or {}))

today = datetime.now(timezone(timedelta(hours=-5))).date()
r = get(f"{ESPN}/scoreboard", params={"dates": today.strftime("%Y%m%d")})
eid = None
if r is not None and r.ok:
    d = r.json()
    evs = d.get("events") or []
    print("events", len(evs))
    if evs:
        e = evs[0]; eid = e.get("id")
        comp = e["competitions"][0]
        print("comp keys", list(comp.keys()))
        c = comp["competitors"][0]
        print("competitor keys", list(c.keys()))
        short(c.get("probables"), 2000)
        short(c.get("leaders"), 800)
if eid:
    r = get(f"{ESPN}/summary", params={"event": eid})
    if r is not None and r.ok:
        d = r.json()
        print("summary keys", list(d.keys()))
        for k in ("gameInfo", "boxscore", "rosters", "injuries", "news", "pickcenter"):
            if k in d:
                print("--", k); short(d[k], 1500)

r = get("https://api-web.nhle.com/v1/schedule/now")
gid = fid = None
if r is not None and r.ok:
    d = r.json()
    for day in d.get("gameWeek") or []:
        for g in day.get("games") or []:
            if g.get("gameState") in ("FUT", "PRE") and not gid:
                gid = g["id"]
            if g.get("gameState") in ("OFF", "FINAL") and not fid:
                fid = g["id"]
    print("upcoming", gid, "finished", fid)
r2 = get("https://api-web.nhle.com/v1/score/now")
if r2 is not None and r2.ok:
    gs = r2.json().get("games") or []
    print("score/now games", len(gs), [g.get("gameState") for g in gs])
    for g in gs:
        if g.get("gameState") in ("OFF", "FINAL") and not fid:
            fid = g["id"]
if gid:
    r = get(f"https://api-web.nhle.com/v1/gamecenter/{gid}/landing")
    if r is not None and r.ok:
        d = r.json()
        print("landing keys", list(d.keys()))
        m = d.get("matchup") or {}
        print("matchup keys", list(m.keys()))
        short(m.get("goalieComparison"), 2500)
    r = get(f"https://api-web.nhle.com/v1/gamecenter/{gid}/right-rail")
    if r is not None and r.ok:
        print("right-rail keys", list(r.json().keys()))
if fid:
    r = get(f"https://api-web.nhle.com/v1/gamecenter/{fid}/boxscore")
    if r is not None and r.ok:
        d = r.json()
        pbs = d.get("playerByGameStats") or {}
        g = (pbs.get("homeTeam") or {}).get("goalies") or []
        print("goalie keys", list(g[0].keys()) if g else None)
        short(g, 1500)

r = get("https://www.dailyfaceoff.com/starting-goalies")
if r is not None and r.ok:
    t = r.text
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
    print("next data", bool(m))
    if m:
        nd = json.loads(m.group(1))
        pp = nd.get("props", {}).get("pageProps", {})
        print("pageProps keys", list(pp.keys()))
        for k, v in pp.items():
            if isinstance(v, list) and v:
                print("list", k, len(v), "item keys", list(v[0].keys()) if isinstance(v[0], dict) else type(v[0]))
                short(v[0], 2500)
    else:
        print("contains Confirmed:", "Confirmed" in t, "Likely" in t)
r = get(f"https://www.dailyfaceoff.com/starting-goalies/{today.isoformat()}")
