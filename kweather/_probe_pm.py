"""Temporary study: public data only (Polymarket NBA game markets, app tables shape)."""
import json
from datetime import datetime, timezone, timedelta


def run_probe(db, cfg, out):
    from .http import Http
    h = Http("kweather-study")
    now = datetime.now(timezone.utc)
    params = {"series_id": "10345", "closed": "false", "limit": 5,
              "end_date_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end_date_max": (now + timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        ev = h.get_json("https://gamma-api.polymarket.com/events", params=params) or []
        out(f"PM events {len(ev)}")
        for e in ev[:2]:
            out("EV " + json.dumps({k: e.get(k) for k in ("slug", "title", "startTime", "endDate")}))
            types = {}
            for m in e.get("markets") or []:
                t = m.get("sportsMarketType")
                types[t] = types.get(t, 0) + 1
                if t in ("moneyline", None) and types[t] <= 2:
                    out("MK " + json.dumps({k: m.get(k) for k in ("question", "groupItemTitle", "sportsMarketType",
                        "outcomes", "outcomePrices", "bestBid", "bestAsk", "slug", "line", "gameStartTime")}))
            out("TYPES " + json.dumps(types))
    except Exception as e:
        out(f"PM error {e}")
    for q in ("SELECT league, COUNT(*) n, MAX(fetched_at) f FROM game_lines GROUP BY league",
              "SELECT league, COUNT(*) n, MAX(fetched_at) f FROM game_weather GROUP BY league",
              "SELECT league, COUNT(DISTINCT norm) n, MAX(game_date) d FROM player_games GROUP BY league",
              "SELECT category, COUNT(*) n, MAX(fetched_at) f FROM market_snapshots GROUP BY category"):
        try:
            out("Q " + q[:40] + " " + json.dumps([dict(r) for r in db.q(q)]))
        except Exception as e:
            out(f"Q error {e}")
    try:
        r = db.q("SELECT team_name, team FROM player_games WHERE league='NFL' LIMIT 3")
        out("NFLTEAM " + json.dumps([dict(x) for x in r]))
        r = db.q("SELECT home, away, home_spread, indoor, start FROM game_lines WHERE league='NFL' ORDER BY start DESC LIMIT 3")
        out("NFLLINE " + json.dumps([dict(x) for x in r]))
        # share of form-against-ish NFL/NBA prop picks with a snapshot at or before created_at
        ps = db.q("SELECT ticker, side, created_at FROM picks WHERE category='props' ORDER BY created_at DESC LIMIT 40")
        hit = 0
        for p in ps:
            s = db.q("SELECT yes_ask, no_ask FROM market_snapshots WHERE ticker=? AND fetched_at<=? ORDER BY fetched_at DESC LIMIT 1",
                     (p["ticker"], p["created_at"]))
            hit += bool(s)
        out(f"SNAPHIT {hit}/{len(ps)}")
        r = db.q("SELECT ticker, label FROM picks WHERE category='sports' AND ticker LIKE 'KXNBAGAME%' ORDER BY created_at DESC LIMIT 3")
        out("NBAGAME " + json.dumps([dict(x) for x in r]))
    except Exception as e:
        out(f"tbl error {e}")
