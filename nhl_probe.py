"""Temporary probe 2: Daily Faceoff starting goalies and NHL schedule/boxscore shapes. Prints only."""
import json, re
import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (kalshi-weather probe)"


def short(x, n=1500):
    print(json.dumps(x, default=str)[:n])


for day in ("2026-11-27", "2026-11-25"):
    r = S.get(f"https://www.dailyfaceoff.com/starting-goalies/{day}", timeout=25)
    print("\n###", r.status_code, day, len(r.text))
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    if not m:
        continue
    pp = json.loads(m.group(1))["props"]["pageProps"]
    d = pp.get("data")
    print("date", pp.get("date"), "specificDate", pp.get("specificDate"), "data type", type(d).__name__)
    if isinstance(d, dict):
        print("data keys", list(d.keys()))
        short(d, 3000)
    elif isinstance(d, list):
        print("games", len(d))
        if d:
            print("game keys", list(d[0].keys()))
            short(d[0], 4000)
            for g in d:
                print({k: v for k, v in g.items() if any(s in k.lower() for s in ("team", "goalie", "status", "name", "date", "strength", "news"))
                       and not isinstance(v, (dict, list))})
    sd = pp.get("stubData")
    print("stubData", type(sd).__name__); short(sd, 600)

r = S.get("https://api-web.nhle.com/v1/schedule/2026-11-27", timeout=25)
d = r.json()
g = d["gameWeek"][0]["games"][0]
print("\n### schedule game keys", list(g.keys()))
short({k: g[k] for k in ("id", "startTimeUTC", "gameState", "awayTeam", "homeTeam") if k in g}, 2000)
r = S.get("https://api-web.nhle.com/v1/gamecenter/2026020386/boxscore", timeout=25)
b = r.json()
print("\n### boxscore keys", list(b.keys()))
print("team keys", list(b["homeTeam"].keys()))
short(b["homeTeam"], 600)
pbs = b["playerByGameStats"]["homeTeam"]
print("groups", list(pbs.keys()))
short(pbs["forwards"][0], 800)
short(pbs["defense"][0], 800)
