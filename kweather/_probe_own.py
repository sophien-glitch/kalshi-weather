"""TEMP probe (deleted after): study of Sophie's own bets. Output is encrypted with a one-time
public key, so only ciphertext reaches the public log."""
import base64, json, os, time

PUB = open(__file__.replace("_probe_own.py", "_probe_own.pub"), "rb").read()


def _s(f):
    try:
        return f()
    except Exception as e:
        return "ERR " + str(e)[:200]


def run(db, cfg):
    from datetime import datetime, timezone
    from . import learning as L
    from .new_sources import ticker_day
    from .http import Http
    from .sources import espn
    from . import gameday as G
    from .bets import _fill_time
    t0 = time.time()
    res = {"errors": []}
    http = Http("kweather-study/1.0")
    # first fill time per market, from the view-only key (read only)
    first = {}
    try:
        from .sources.kalshi_account import KalshiAccount
        acct = KalshiAccount(http, cfg["kalshi"]["base_urls"], os.environ)
        since = datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp()
        for f in acct.fills(since):
            t = (f.get("ticker") or f.get("market_ticker") or "").upper()
            ft = _fill_time(f)
            if t and ft and (t not in first or ft < first[t]):
                first[t] = ft
    except Exception as e:
        res["errors"].append("fills: " + str(e)[:200])
    res["n_first"] = len(first)
    # her bets
    bets = []
    boards = {}
    for r in db.q("SELECT * FROM bet_results"):
        x = {k: r[k] for k in ("ticker", "side", "price", "contracts", "fees", "status", "pnl", "followed_pick",
                               "day", "label", "sold_price")}
        x["gday"] = _s(lambda: ticker_day(r["ticker"] or "")[0])
        ft = first.get((r["ticker"] or "").upper())
        x["first"] = ft.isoformat() if ft else None
        ps = db.q("SELECT * FROM picks WHERE ticker=?", (r["ticker"],))
        x["picks"] = []
        for p in ps:
            y = {k: p[k] for k in p.keys() if k in ("side", "created_at", "last_flagged_at", "price", "prob", "fee",
                                                    "ev_cents", "reason", "result", "pnl_dollars", "tier",
                                                    "market_date", "category")}
            y["why"] = _s(lambda: L.practice_reason(p, cfg))
            y["kind"] = _s(lambda: L.kind_name(L.health_kind(p)))
            x["picks"].append(y)
        if time.time() - t0 < 600:
            info = _s(lambda: G.parse_bet(r["ticker"], r["label"]))
            if isinstance(info, dict) and info.get("date"):
                key = (info["sport"], str(info["date"]))
                if key not in boards:
                    params = {"dates": info["date"].strftime("%Y%m%d"), "limit": 400}
                    if G.GROUPS.get(info["sport"]):
                        params["groups"] = G.GROUPS[info["sport"]]
                    boards[key] = _s(lambda: G.board_games(espn.scoreboard(http, info["sport"], **params)))
                gs = boards[key] if isinstance(boards[key], list) else []
                pt = _s(lambda: G._player_team(db, info["league"], info["player"])) if info.get("kind") == "prop" else None
                if isinstance(pt, str) and pt.startswith("ERR"):
                    pt = None
                g = _s(lambda: G.find_game(info, gs, pt)) if gs else None
                if isinstance(g, tuple) and g[0]:
                    x["start"] = str(g[0].get("start"))
                x["sport"] = info.get("sport")
                x["bkind"] = info.get("kind")
        bets.append(x)
    res["bets"] = bets
    res["boards_err"] = [str(k) for k, v in boards.items() if not isinstance(v, list)][:20]
    # every app pick since Nov 20, compact
    pk = []
    for p in db.q("SELECT * FROM picks WHERE market_date >= '2026-11-20'"):
        y = {k: p[k] for k in p.keys() if k in ("ticker", "side", "market_date", "created_at", "price", "fee",
                                                "result", "pnl_dollars", "tier", "category", "ev_cents", "prob")}
        y["why"] = _s(lambda: L.practice_reason(p, cfg))
        y["kind"] = _s(lambda: L.kind_name(L.health_kind(p)))
        pk.append(y)
    res["picks"] = pk
    res["health"] = _s(lambda: {kk: {a: v.get(a) for a in v if a in ("n", "won", "pnl", "avg_cents", "label", "days")}
                                 for kk, v in L.kind_health(db, cfg).items()})
    res["secs"] = round(time.time() - t0)
    data = json.dumps(res, default=str).encode()
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    ct = Fernet(key).encrypt(data)
    pub = serialization.load_pem_public_key(PUB)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    print("PROBEKEY " + base64.b64encode(ek).decode())
    s = ct.decode()
    for i in range(0, len(s), 3000):
        print("PROBECT %04d %s" % (i // 3000, s[i:i + 3000]))
