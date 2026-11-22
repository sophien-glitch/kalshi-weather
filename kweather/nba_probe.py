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
    now = now or datetime.now(timezone.utc)
    a = (now - timedelta(days=30)).strftime("%Y%m%d")
    b = (now - timedelta(days=1)).strftime("%Y%m%d")
    for rng in (b, f"{(now - timedelta(days=6)).strftime('%Y%m%d')}-{b}"):
        r = requests.get(f"{E}/basketball/nba/scoreboard", params={"dates": rng}, headers=UA, timeout=25)
        print("nba", rng, r.status_code, len(r.json().get("events") or []) if r.ok else r.text[:100])
    for prm in ({"dates": b}, {"seasontype": 2, "week": 11}, {"dates": "2026", "seasontype": 2, "week": 11}):
        r = requests.get(f"{E}/football/nfl/scoreboard", params=prm, headers=UA, timeout=25)
        print("nfl", prm, r.status_code, len(r.json().get("events") or []) if r.ok else r.text[:100],
              (r.json().get("week") if r.ok else ""), (r.json().get("season") if r.ok else ""))
    show("basketball/nba", b)
    show("football/nfl", (now - timedelta(days=5)).strftime("%Y%m%d"))
    return
    r = requests.get("https://official.nba.com/nba-injury-report-2026-27-season/", headers=UA, timeout=25)
    import re, io
    links = re.findall(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[\w-]+\.pdf", r.text)
    print("\nlinks", len(links), links[-3:], "sorted last", sorted(set(links))[-2:])
    from pypdf import PdfReader
    pdf = requests.get(links[-1], headers=UA, timeout=25).content
    rd = PdfReader(io.BytesIO(pdf))
    txt = " ".join(" ".join(p.extract_text().split()) for p in rd.pages)
    print("pages", len(rd.pages), "chars", len(txt))
    print(txt[:2500])
    print("....")
    print(txt[-1200:])
