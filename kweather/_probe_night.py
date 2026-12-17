"""TEMP probe (deleted after): Dec 17 night review. Output is encrypted with a one-time public
key, so only ciphertext reaches the public log."""
import base64, json
from collections import defaultdict

PUB = open(__file__.replace("_probe_night.py", "_probe_night.pub"), "rb").read()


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
    from .sources.kalshi import KalshiClient
    from .sources import espn
    from . import gameday as G
    from .closing import odds_age_hours
    res = {}
    http = Http("kweather-study/1.0")
    k = KalshiClient(http, cfg["kalshi"]["base_urls"])
    # her bets
    b = db.q("SELECT * FROM bet_results")
    res["meta"] = _s(lambda: [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    allt = {"n": 0, "pnl": 0.0}
    rows = []
    for r in b:
        st = r["status"] or "open"
        if st in ("won", "lost", "sold"):
            allt["n"] += 1
            allt["pnl"] += float(r["pnl"] or 0)
        d, _ = ticker_day(r["ticker"] or "")
        if (d or "")[-10:] in ("2026-12-16", "2026-12-17") or "CLOWNEY" in (r["ticker"] or "").upper() \
                or "STEWART" in (r["ticker"] or "").upper():
            x = dict(r)
            x["gday"] = d
            rows.append(x)
    res["alltime"] = allt
    # live market for each of those + the matching pick
    mk = {}
    for x in rows:
        t = x["ticker"]
        if t and t not in mk:
            m = _s(lambda: k.market(t))
            if isinstance(m, dict):
                keep = {kk: m.get(kk) for kk in ("status", "result", "close_time", "expiration_time",
                        "expected_expiration_time", "settlement_ts", "settlement_value_dollars", "yes_bid_dollars",
                        "no_bid_dollars", "last_price_dollars", "title", "yes_sub_title", "can_close_early",
                        "early_close_condition", "expiration_value")}
                if "CLOWNEY" in t.upper() or "STEWART" in t.upper():
                    keep["rules_primary"] = m.get("rules_primary")
                    keep["rules_secondary"] = m.get("rules_secondary")
                mk[t] = keep
            else:
                mk[t] = m
        p = db.q("SELECT * FROM picks WHERE ticker=? AND side=?", (t, x["side"]))
        x["pick"] = dict(p[0]) if p else None
        if p:
            x["pick"]["why"] = _s(lambda: L.practice_reason(p[0], cfg))
    res["bets"] = rows
    res["markets"] = mk
    # practice picks by market_date
    pk = db.q("SELECT * FROM picks WHERE market_date >= '2026-12-15'")
    prac = []
    boards = {}
    for r in pk:
        x = {kk: r[kk] for kk in r.keys() if kk in ("id", "created_at", "last_flagged_at", "category", "ticker",
             "market_date", "label", "side", "prob", "price", "fee", "ev_cents", "reason", "result",
             "settled_at", "tier", "odds_at")}
        x["why"] = _s(lambda: L.practice_reason(r, cfg))
        x["kind"] = _s(lambda: L.kind_name(L.health_kind(r)))
        x["age"] = _s(lambda: odds_age_hours(r))
        if x["why"] is None and str(r["market_date"])[:10] == "2026-12-16":
            info = _s(lambda: G.parse_bet(r["ticker"], r["label"]))
            if isinstance(info, dict) and info.get("date"):
                key = (info["sport"], info["date"])
                if key not in boards:
                    params = {"dates": info["date"].strftime("%Y%m%d"), "limit": 400}
                    if G.GROUPS.get(info["sport"]):
                        params["groups"] = G.GROUPS[info["sport"]]
                    boards[key] = _s(lambda: G.board_games(espn.scoreboard(http, info["sport"], **params)))
                gs = boards[key] if isinstance(boards[key], list) else []
                pt = G._player_team(db, info["league"], info["player"]) if info["kind"] == "prop" else None
                g, _ = _s(lambda: G.find_game(info, gs, pt)) if gs else (None, None)
                x["start"] = g["start"] if g else None
        prac.append(x)
    res["picks"] = prac
    res["health"] = _s(lambda: {kk: {"label": v.get("label"), "n": (v.get("st") or v).get("n") if isinstance(v, dict) else None,
                                      "raw": {a: v.get(a) for a in v if a in ("n", "won", "pnl", "avg_cents", "label", "days")}}
                                 for kk, v in L.kind_health(db, cfg).items()})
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
