"""Temporary: ESPN box score shapes for NBA and NFL."""
import json
from datetime import datetime, timedelta, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (kalshi-weather-personal)", "Accept": "application/json"}
E = "https://site.api.espn.com/apis/site/v2/sports"


def show(sport, rng):
    r = requests.get(f"{E}/{sport}/scoreboard", params={"dates": rng, "limit": 500}, headers=UA, timeout=25)
    print(f"\n{sport} scoreboard {rng}: {r.status_code} {len(r.content)} bytes")
    evs = r.json().get("events") or []
    print("  events", len(evs))
    done = [e for e in evs if ((e.get("status") or {}).get("type") or {}).get("completed")]
    print("  completed", len(done), "season types", sorted({str((e.get("season") or {}).get("type")) for e in evs}))
    if not done:
        return
    e = done[-1]
    print("  event", e["id"], e.get("name"), e.get("date"), "season", e.get("season"))
    c = (e.get("competitions") or [{}])[0]
    print("  competitors", [(x.get("homeAway"), (x.get("team") or {}).get("abbreviation"), (x.get("team") or {}).get("displayName")) for x in c.get("competitors") or []])
    s = requests.get(f"{E}/{sport}/summary", params={"event": e["id"]}, headers=UA, timeout=25)
    print(f"  summary: {s.status_code} {len(s.content)} bytes")
    bp = (s.json().get("boxscore") or {}).get("players") or []
    for team in bp[:1]:
        print("  team", (team.get("team") or {}).get("abbreviation"), (team.get("team") or {}).get("displayName"))
        for grp in team.get("statistics") or []:
            print("   group", grp.get("name"), "keys", grp.get("keys"), "labels", grp.get("labels"))
            ath = grp.get("athletes") or []
            for a in ath[:2] + [x for x in ath if x.get("didNotPlay")][:1]:
                print("    ", json.dumps({k: v for k, v in a.items() if k != "athlete"})[:300],
                      (a.get("athlete") or {}).get("displayName"), (a.get("athlete") or {}).get("id"),
                      ((a.get("athlete") or {}).get("position") or {}).get("abbreviation"))
    inj = s.json().get("injuries")
    print("  summary injuries sample", json.dumps(inj)[:400] if inj else None)


def probe(now=None):
    r = requests.get(f"{E}/football/nfl/scoreboard", headers=UA, timeout=25).json()
    print("nfl default week", (r.get("week") or {}).get("number"), r.get("season"), len(r.get("events") or []))
    r = requests.get(f"{E}/football/nfl/scoreboard", params={"seasontype": 2, "week": 11}, headers=UA, timeout=25).json()
    e = [x for x in r["events"] if x["status"]["type"]["completed"]][0]
    print("event", e["id"], e["name"], e["date"])
    s = requests.get(f"{E}/football/nfl/summary", params={"event": e["id"]}, headers=UA, timeout=25).json()
    team = s["boxscore"]["players"][0]
    print("team", team["team"]["abbreviation"])
    for grp in team["statistics"]:
        print(" group", grp.get("name"), grp.get("keys"), grp.get("labels"))
        for a in grp["athletes"][:2]:
            print("   ", a["athlete"]["displayName"], a["athlete"].get("id"), a.get("stats"), list(a))
