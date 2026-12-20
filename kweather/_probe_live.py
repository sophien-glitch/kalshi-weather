"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwra0AzXzjzACwzyMh1im
MwpPZviIGaKi8FD0spGcvdyJyoQF/1ypi+DfbPvtYe0NrwUSPaVI6/phq/RQ4Zoq
Ec//8K0bTQosRvXltIJI+N8paFtz8/pc+sioNu+slVWJPD3AVnUzMCVKsxNjSmt6
vTJM7/SKjzPfECbdhCIusMZFiBiDSPn6I1U73gFtrKQWlbEV0ayJo9nwoqQaSsYE
H6AMRzbpK0oALbBr5V8RZ9Y1glljoHJ8m6qCd12xBIPkkjDKEJd/tJt9V7sX03jr
KZ8fP+Acir3TA/UIDLAo16nN5/cltPQAG2kM7Rq0JEM6lDOk2wepHgvuxxIbMxRl
Py8WgiAxsTjcdieGjf/7h2WsHCQiNxd2f3Q/glN6OdglaLjEdnaDKAIk5muFr2RE
iArwU7n+KpZcGTT36yDb+5IuEvofAS8FgHAjJA3x5/aVkKKQ4l6PUhbl7EgNNuy2
AT6WRswAfc9BPtZcaNYcYFbQw0sKxiJmniw/+dbfQ3zFAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, math, statistics
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .http import Http
    from .sources import espn
    from .sources.sgo import norm_name
    from .gameday import _label_player
    from .ingame import pace_chance, prop_chance, phi
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    h = Http(user_agent="kalshi-weather-check")
    # A. Murray tonight
    try:
        sb = espn.scoreboard(h, "basketball/nba", dates="20261219")
        for e in sb.get("events") or []:
            if "DEN" in (e.get("shortName") or "") or "Nuggets" in (e.get("name") or ""):
                st = e.get("status") or {}
                P("A game", e.get("shortName"), st.get("period"), st.get("displayClock"), (st.get("type") or {}).get("state"))
                s = espn.summary(h, "basketball/nba", e["id"])
                for team in (s.get("boxscore") or {}).get("players") or []:
                    for grp in team.get("statistics") or []:
                        keys = grp.get("keys") or []
                        for a in grp.get("athletes") or []:
                            nm = (a.get("athlete") or {}).get("displayName") or ""
                            if "Murray" in nm:
                                P("A box", nm, json.dumps(dict(zip(keys, a.get("stats") or []))), "starter", a.get("starter"), "active", a.get("active"))
                for c in ((s.get("header") or {}).get("competitions") or [{}])[0].get("competitors") or []:
                    P("A score", c.get("homeAway"), c.get("score"))
    except Exception as ex:
        P("A ERR", type(ex).__name__, str(ex)[:200])
    rows = db.q("""SELECT game_date, minutes, played, stats FROM player_games WHERE league='NBA' AND norm=? ORDER BY game_date DESC LIMIT 12""",
                (norm_name("Jamal Murray"),))
    P("A murray last games", json.dumps([(r["game_date"], r["minutes"], (json.loads(r["stats"] or "{}")).get("points")) for r in rows]))
    # B. in-game prop snapshots: Looking bad vs what happened
    res = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements")}
    lab = {}
    for r in db.q("SELECT ticker, label FROM market_snapshots WHERE series LIKE 'KXNBA%' GROUP BY ticker"):
        lab[r["ticker"]] = r["label"]
    for r in db.q("SELECT ticker, label FROM picks WHERE ticker LIKE 'KXNBA%'"):
        lab.setdefault(r["ticker"], r["label"])
    snaps = db.q("""SELECT * FROM ingame_snaps WHERE kind='prop' AND sport='basketball/nba' AND stat='points'
                    AND have IS NOT NULL AND line IS NOT NULL AND frac IS NOT NULL ORDER BY snapped_at""")
    P("B snaps", len(snaps))
    avgc = {}
    def avg10(tk, day):
        nm = norm_name(_label_player(lab.get(tk) or ""))
        k = (nm, day)
        if k not in avgc:
            rr = db.q("""SELECT stats, minutes FROM player_games WHERE league='NBA' AND norm=? AND game_date < ? AND played=1
                         ORDER BY game_date DESC LIMIT 10""", (nm, day))
            pts = [json.loads(x["stats"] or "{}").get("points") for x in rr]
            pts = [p for p in pts if p is not None]
            avgc[k] = statistics.mean(pts) if len(pts) >= 5 else None
        return avgc[k]
    pts_rows = []
    for s in snaps:
        r_ = res.get(s["ticker"])
        if r_ not in ("yes", "no"):
            continue
        x, L, f = s["have"], s["line"], s["frac"]
        if x >= L or f < 0.2 or f > 0.98:
            continue
        rem = 1 - f
        proj = x + rem * (x + rem * L)
        m = (proj - L) / max(L, 1)
        bid, ask = s["yes_bid"], s["yes_ask"]
        if bid is None or ask is None or ask <= 0 or ask >= 1:
            continue
        mid = (bid + ask) / 2
        day = str(s["snapped_at"])[:10]
        a10 = avg10(s["ticker"], (datetime.fromisoformat(day) - timedelta(hours=0)).date().isoformat())
        alt = None
        if a10:
            more = rem * a10
            alt = pace_chance("points", x, L, more)
        pts_rows.append({"tk": s["ticker"], "at": s["snapped_at"], "won": r_ == "yes", "m": m, "app": s["chance_yes"],
                         "mid": mid, "ask": ask, "bid": bid, "f": f, "alt": alt, "side": s["side"]})
    P("B usable snaps", len(pts_rows), "markets", len({r["tk"] for r in pts_rows}))
    def summ(name, xs, key="mid"):
        if not xs:
            P("  %-48s n=0" % name); return
        n = len(xs); w = sum(x["won"] for x in xs)
        P("  %-48s n=%4d yes_won=%4d kalshi_said=%6.1f app_said=%6.1f alt_said=%s" % (
            name, n, w, sum(x["mid"] for x in xs), sum(x["app"] or 0 for x in xs),
            ("%6.1f" % sum(x["alt"] for x in xs if x["alt"] is not None)) + "/%d" % sum(1 for x in xs if x["alt"] is not None)))
    first = {}
    for r in pts_rows:
        first.setdefault((r["tk"], "bad" if r["m"] <= -0.15 else "ok" if r["m"] >= 0.15 else "close"), r)
    for lab_ in ("bad", "close", "ok"):
        summ("Yes side, first '%s' moment per market" % lab_, [v for k, v in first.items() if k[1] == lab_])
    bad = [v for k, v in first.items() if k[1] == "bad"]
    for lo, hi in ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 1.01)):
        summ("  bad, Kalshi %d-%d%%" % (lo * 100, hi * 100), [x for x in bad if lo <= x["mid"] < hi])
    # Brier per snapshot
    def brier(key):
        xs = [r for r in pts_rows if r.get(key) is not None]
        return statistics.mean((r[key] - r["won"]) ** 2 for r in xs), len(xs)
    P("B brier kalshi %.4f/%d app %.4f/%d alt %.4f/%d" % (*brier("mid"), *brier("app"), *brier("alt")))
    # selling vs holding at first bad, Yes holders (her bets): sell at bid after fee vs hold to settle
    hold = sell = 0.0; n = 0
    for x in bad:
        if x["side"] != "yes":
            continue
        n += 1
        hold += 1.0 if x["won"] else 0.0
        sell += x["bid"] - taker_fee_total(x["bid"], 1, 0.07)
    P("B at first 'bad', Yes side: n=%d hold-to-end value %.2f vs sell-at-bid after fee %.2f (per share totals)" % (n, hold, sell))
    return "\n".join(out)


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception:
            import traceback
            t = "ERR " + traceback.format_exc()
    data = zlib.compress(t.encode(), 9)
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
