"""Temporary: can the cloud runner reach free NBA box scores and injury reports?"""
import io
import re
from datetime import datetime, timedelta, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (kalshi-weather-personal)", "Accept": "application/json, */*"}


def _get(url, **kw):
    try:
        r = requests.get(url, headers=kw.pop("headers", UA), timeout=25, **kw)
        return r
    except Exception as e:
        print(f"  !! {url}: {str(e)[:200]}")
        return None


def probe(now=None):
    now = now or datetime.now(timezone.utc)
    print("\nNBA data probe")
    r = _get("https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json")
    gid = None
    if r is not None:
        print(f"  schedule: {r.status_code} {len(r.content)} bytes")
        try:
            j = r.json()
            ls = j["leagueSchedule"]
            print("  season", ls.get("seasonYear"), "keys", list(ls)[:8])
            games = [g for d in ls["gameDates"] for g in d["games"]]
            print("  games", len(games), "game keys", list(games[0])[:40])
            done = [g for g in games if g.get("gameStatus") == 3]
            print("  finished", len(done), "last:", [(g["gameId"], g.get("gameDateTimeUTC"), g.get("gameLabel"), g.get("gameSubtype"), g["awayTeam"].get("teamTricode"), g["homeTeam"].get("teamTricode")) for g in done[-3:]])
            gid = done[-1]["gameId"] if done else None
        except Exception as e:
            print("  schedule parse failed", e)
    if gid:
        r = _get(f"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{gid}.json")
        if r is not None:
            print(f"  boxscore {gid}: {r.status_code} {len(r.content)} bytes")
            try:
                g = r.json()["game"]
                print("  game keys", list(g)[:30])
                p = g["homeTeam"]["players"][0]
                print("  player keys", list(p))
                print("  player sample", {k: p[k] for k in p if k != "statistics"})
                print("  stat keys", list(p["statistics"]))
                print("  stat sample", {k: p["statistics"][k] for k in ("minutes", "points", "reboundsTotal", "assists", "threePointersMade") if k in p["statistics"]})
            except Exception as e:
                print("  boxscore parse failed", e)
    r = _get("https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json")
    if r is not None:
        print(f"  today's scoreboard: {r.status_code}")
    r = _get("https://stats.nba.com/stats/playergamelogs?Season=2026-27&SeasonType=Regular%20Season&LeagueID=00",
             headers=dict(UA, Referer="https://www.nba.com/", Origin="https://www.nba.com"))
    if r is not None:
        print(f"  stats.nba.com playergamelogs: {r.status_code} {len(r.content)} bytes")
    r = _get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries")
    if r is not None:
        print(f"  ESPN injuries: {r.status_code} {len(r.content)} bytes")
        try:
            j = r.json()
            teams = j.get("injuries") or []
            print("  teams", len(teams), "keys", list(j)[:10])
            if teams:
                t = teams[0]
                print("  team keys", list(t))
                inj = (t.get("injuries") or [{}])[0]
                print("  injury keys", list(inj))
                print("  sample", {k: inj.get(k) for k in ("status", "shortComment", "date", "type", "details")},
                      (inj.get("athlete") or {}).get("displayName"))
                comments = [i.get("shortComment") or "" for tt in teams for i in tt.get("injuries") or []]
                mins = [c for c in comments if re.search(r"minute", c, re.I)]
                print("  comments mentioning minutes:", len(mins), mins[:3])
                print("  statuses", sorted({i.get("status") for tt in teams for i in tt.get("injuries") or []}))
        except Exception as e:
            print("  ESPN parse failed", e)
    for url in ("https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries",
                "https://www.nfl.com/injuries/",
                "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
                "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/1966/gamelog"):
        r = _get(url)
        if r is not None:
            print(f"  {url}: {r.status_code} {len(r.content)} bytes")
            if "football/nfl/injuries" in url and r.status_code == 200:
                try:
                    teams = r.json().get("injuries") or []
                    allinj = [i for t in teams for i in t.get("injuries") or []]
                    print("  NFL injuries", len(allinj), "statuses", sorted({i.get("status") for i in allinj}))
                    if allinj:
                        i = allinj[0]
                        print("  sample", i.get("status"), (i.get("athlete") or {}).get("displayName"),
                              (i.get("athlete") or {}).get("position"), i.get("shortComment"), i.get("details"),
                              "type", i.get("type"))
                except Exception as e:
                    print("  NFL parse failed", e)
            if "scoreboard" in url and r.status_code == 200:
                ev = (r.json().get("events") or [{}])[0]
                print("  NFL event", ev.get("id"), ev.get("name"), ev.get("date"))
                if ev.get("id"):
                    rr = _get(f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={ev['id']}")
                    if rr is not None:
                        print(f"  NFL summary: {rr.status_code} keys {list(rr.json())[:15] if rr.status_code == 200 else ''}")
    for page in ("https://official.nba.com/nba-injury-report-2026-27-season/",
                 "https://official.nba.com/nba-injury-report-2026-27/",
                 "https://official.nba.com/nba-injury-report-2025-26/"):
        r = _get(page, headers={"User-Agent": UA["User-Agent"]})
        if r is not None:
            links = re.findall(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[\w-]+\.pdf", r.text)
            print(f"  {page}: {r.status_code}, {len(links)} pdf links, last {links[-1:]} first {links[:1]}")
    et = now + timedelta(hours=-5)
    t = et.replace(minute=(et.minute // 15) * 15, second=0, microsecond=0)
    found = None
    for i in range(16):
        tt = t - timedelta(minutes=15 * i)
        url = ("https://ak-static.cms.nba.com/referee/injury/Injury-Report_"
               + tt.strftime("%Y-%m-%d_%I_%M%p") + ".pdf")
        r = _get(url, headers={"User-Agent": UA["User-Agent"]})
        print(f"  {url[-40:]}: {r.status_code if r is not None else 'err'}")
        if r is not None and r.status_code == 200:
            found = r
            break
    if found is not None:
        try:
            from pypdf import PdfReader
            rd = PdfReader(io.BytesIO(found.content))
            print("  pdf pages", len(rd.pages))
            txt = rd.pages[0].extract_text()
            print("  ---- plain text page 1 ----")
            print(txt[:3500])
            print("  ---- layout text page 1 ----")
            print(rd.pages[0].extract_text(extraction_mode="layout")[:3500])
            if len(rd.pages) > 1:
                print("  ---- plain text page 2 ----")
                print(rd.pages[1].extract_text()[:1500])
        except Exception as e:
            print("  pdf read failed", e)
