"""Temporary study probe (public market data only): why some practice picks never settle."""
import json


def run(db, cfg):
    from kweather.config import user_agent
    from kweather.http import Http
    from kweather.sources.kalshi import KalshiClient
    k = KalshiClient(Http(user_agent(cfg)), cfg["kalshi"]["base_urls"])
    rows = db.q("""SELECT p.id, p.ticker, p.market_date, p.side, p.category, p.created_at FROM picks p
                   WHERE p.result IS NULL AND p.market_date < '2026-12-17' ORDER BY p.market_date""")
    print("STUCK", len(rows))
    for r in rows:
        t = r["ticker"]
        ev = db.q("SELECT COUNT(*) n, MIN(event_ticker) e FROM evaluations WHERE ticker=?", (t,))[0]
        st = db.q("SELECT result FROM settlements WHERE ticker=?", (t,))
        try:
            m = k.market(t)
        except Exception as e:
            m = {"err": str(e)[:120]}
        keep = {x: m.get(x) for x in ("status", "result", "settlement_value", "settlement_value_dollars",
                                     "expiration_value", "close_time", "settlement_ts", "can_close_early",
                                     "event_ticker", "err")}
        print("ROW", json.dumps({"t": t, "d": r["market_date"], "side": r["side"], "evals": ev["n"],
                                 "ev": ev["e"], "settle_row": [s["result"] for s in st], **keep}))
    # do event_markets lists include them?
    seen = {}
    for r in rows[:80]:
        e = r["ticker"].rsplit("-", 1)[0]
        if e in seen:
            continue
        try:
            ms = k.event_markets(e)
            seen[e] = len(ms)
            tick = {x.get("ticker"): (x.get("status"), x.get("result")) for x in ms}
            print("EVENT", e, len(ms), json.dumps(tick.get(r["ticker"])))
        except Exception as ex:
            print("EVENT", e, "err", str(ex)[:120])
