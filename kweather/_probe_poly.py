"""Temporary probe: what Polymarket's public data looks like for tonight's NBA props.
Public market data only; nothing about her account."""
import json
import requests

G = "https://gamma-api.polymarket.com"


def _get(path, **p):
    r = requests.get(G + path, params=p, timeout=25, headers={"User-Agent": "kalshi-weather"})
    print("GET", path, p, r.status_code)
    return r.json() if r.ok else None


def run(db, cfg):
    sp = _get("/sports") or []
    for s in sp:
        if str(s.get("sport", "")).lower() in ("nba", "ncaab", "nfl", "cbb"):
            print("SPORT", json.dumps(s)[:300])
    mt = _get("/sports/market-types")
    print("MARKETTYPES", json.dumps(mt)[:1500])
    nba = next((s for s in sp if str(s.get("sport", "")).lower() == "nba"), {})
    ser = nba.get("series")
    ev = _get("/events", series_id=ser, closed="false", limit=20, order="startDate", ascending="true") or []
    print("EVENTS", len(ev))
    for e in ev[:20]:
        ms = e.get("markets") or []
        types = {}
        for m in ms:
            types[m.get("sportsMarketType")] = types.get(m.get("sportsMarketType"), 0) + 1
        print("EV", e.get("slug"), e.get("startDate"), e.get("endDate"), len(ms), types)
    # one event with the most markets: sample its prop markets
    big = max(ev, key=lambda e: len(e.get("markets") or []), default=None)
    if big:
        for m in (big.get("markets") or [])[:400]:
            if (m.get("sportsMarketType") or "") not in ("moneyline", "spreads", "totals"):
                print("M", json.dumps({k: m.get(k) for k in ("question", "slug", "sportsMarketType", "line",
                      "outcomes", "outcomePrices", "bestBid", "bestAsk", "lastTradePrice", "liquidityNum",
                      "volumeNum", "gameStartTime", "groupItemTitle", "closed", "active")})[:400])
    # keyset with game filter / props via markets endpoint
    mk = _get("/markets", sports_market_types="points", closed="false", limit=10)
    print("MK_POINTS", json.dumps(mk)[:1500] if mk else mk)
    se = _get("/public-search", q="Pritchard", limit_per_type=5)
    print("SEARCH", json.dumps(se)[:2500] if se else se)
