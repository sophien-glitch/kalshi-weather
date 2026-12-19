"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAiy6B9XhFjy65lziZ6pvD
1bntOtShQH1tU+Dxr8km2ZeNbP00C3xla3tzpYNC8mQ1TgjxFXZHDccpGFPk9vvA
ZFEUAMZlyhOUoLo7VCuoo6FC9Dc+c1I/e/9U1rcunsd8QUtTTSnPm8i03KdUhiHb
mKhnZ9CITDBPgVnwKatqP/xexspDiH1dT+6FyUCD7XipyKh2LQYx6IsZFIa9xjCH
OtRkmGpGcaCqlpSYbLE+sCIvSheN0wYQsf6eWWXY01BY49AIGjnpWT7hU/GHljwu
RRTuox1jmlCqWvGUsRaFDk0JGeSnLrz76RPIs2In9igwIp2SvwX6hAjz/TMq2DSv
6qRspLRRlRUndHc5IePRke7YtuMs86QcJmrnr1xoARfHn4r1vyzPXTUq1JNofLSr
3oU+9/d1c20jFQEG7eSyhCI7v4sQIx5DV3casl288+sfuv++Nye0bYmw8jHpGC8p
HbzLNCsw9bPlUViCtt/sUehU9dvblK4WNltUX7h7AKTnAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json, statistics, bisect
    from collections import defaultdict, Counter
    from datetime import datetime, timedelta, timezone
    from . import learning as L
    from .gameday import _label_player
    from .sources.sgo import norm_name
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def agg(name, rs, key=None):
        rs = [r for r in rs if r["result"] in ("won", "lost")]
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "won" for r in rs)
        exp = sum(r["prob"] or 0 for r in rs); pnl = sum((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in rs)
        P("  %-48s n=%4d won=%4d exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, exp, pnl, 100 * pnl / n))
    # ===== 1. NBA opponent defense by position
    try:
        pg = [dict(r) for r in db.q("SELECT game_id, game_date, norm, team_name, position, played, stats FROM player_games WHERE league='NBA' AND game_date >= '2026-10-15'")]
        P("1 player_games rows", len(pg), "positions", json.dumps(Counter(r["position"] for r in pg).most_common(12)))
        def posg(p):
            p = (p or "").upper()
            return "C" if p.startswith("C") else "F" if "F" in p else "G" if "G" in p else None
        games = defaultdict(lambda: defaultdict(list))   # game -> team -> rows
        gdate = {}
        for r in pg:
            games[r["game_id"]][r["team_name"]].append(r)
            gdate[r["game_id"]] = str(r["game_date"])[:10]
        # allowed[team] = list of (date, {pos: points scored by opponents at pos})
        allowed = defaultdict(list)
        for gid, teams in games.items():
            if len(teams) != 2:
                continue
            a, b = list(teams)
            for me, opp in ((a, b), (b, a)):
                d = defaultdict(float)
                for r in teams[opp]:
                    if not r["played"]:
                        continue
                    try:
                        pts = float(json.loads(r["stats"] or "{}").get("points") or 0)
                    except (TypeError, ValueError):
                        pts = 0
                    pp = posg(r["position"])
                    if pp:
                        d[pp] += pts
                allowed[me].append((gdate[gid], dict(d)))
        for t in allowed:
            allowed[t].sort()
        allg = sorted((d, t, v) for t, lst in allowed.items() for d, v in lst)
        def ratio(team, pos, day):
            lst = [v for d, v in allowed.get(team, []) if d < day][-15:]
            if len(lst) < 5:
                return None
            mine = statistics.mean(v.get(pos, 0) for v in lst)
            lo = (datetime.fromisoformat(day) - timedelta(days=30)).date().isoformat()
            lg = [v.get(pos, 0) for d, t, v in allg if lo <= d < day]
            if len(lg) < 30:
                return None
            avg = statistics.mean(lg)
            return mine / avg if avg else None
        byday = defaultdict(dict)
        for r in pg:
            byday[(r["norm"], str(r["game_date"])[:10])] = r
        pk = db.q("""SELECT * FROM picks WHERE category='props' AND ticker LIKE 'KXNBAPTS-%' AND result IN ('won','lost')
                     AND market_date >= '2026-11-20'""")
        rows = []
        miss = Counter()
        for r in pk:
            nm = norm_name(_label_player(r["label"]))
            md = str(r["market_date"])[:10]
            me = byday.get((nm, md)) or byday.get((nm, (datetime.fromisoformat(md) + timedelta(days=1)).date().isoformat()))
            if not me:
                miss["no game row"] += 1; continue
            teams = games.get(me["game_id"]) or {}
            opp = [t for t in teams if t != me["team_name"]]
            if len(opp) != 1:
                miss["no opponent"] += 1; continue
            pos = posg(me["position"])
            if not pos:
                miss["no pos"] += 1; continue
            x = ratio(opp[0], pos, str(me["game_date"])[:10])
            if x is None:
                miss["no history"] += 1; continue
            rows.append((x, r, pos))
        P("1 points picks matched", len(rows), "missed", json.dumps(miss))
        xs = sorted(x for x, _, _ in rows)
        if xs:
            t1, t2 = xs[len(xs) // 3], xs[2 * len(xs) // 3]
            P("1 tertile cutoffs %.3f %.3f" % (t1, t2))
            def band(x):
                return "tough" if x < 0.92 else "soft" if x > 1.08 else "average"
            for side in ("yes", "no"):
                for scope, sel in (("all", lambda r: True), ("betnow", lambda r: L.practice_reason(r, cfg) is None)):
                    g = defaultdict(list)
                    for x, r, pos in rows:
                        if r["side"] == side and sel(r):
                            g[band(x)].append(r)
                            g["tertile " + ("1 toughest" if x < t1 else "3 softest" if x >= t2 else "2 middle")].append(r)
                            g["pos %s %s" % (pos, band(x))].append(r)
                    P("== 1 points %s %s (tough<0.92, soft>1.08 of league avg allowed to the position)" % (side, scope))
                    for k in sorted(g):
                        agg(k, g[k])
    except Exception:
        import traceback
        P("1 ERR", traceback.format_exc()[-800:])
    # ===== 2. College ESPN BPI vs Kalshi price
    try:
        from .sports import team_matches, _norm
        def same(a, b):
            return _norm(a) == _norm(b) or team_matches(a, b) or team_matches(b, a)
        ep = db.q("SELECT * FROM espn_predictor WHERE league IN ('College basketball', \"Women's college basketball\")")
        P("2 espn_predictor rows", len(ep), json.dumps(Counter(r["league"] for r in ep)))
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE 'KXNCAA%BGAME%'")}
        res = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements WHERE ticker LIKE 'KXNCAA%BGAME%'")}
        mk = defaultdict(list)
        for r in db.q("""SELECT ticker, event_ticker, market_date, label, series FROM market_snapshots
                         WHERE series IN ('KXNCAAMBGAME','KXNCAAWBGAME') GROUP BY ticker"""):
            mk[(r["series"], str(r["market_date"])[:10])].append(dict(r))
        # team results history for recent form
        hist = defaultdict(list)
        for (series, day), ms in mk.items():
            for m in ms:
                if res.get(m["ticker"]) in ("yes", "no"):
                    hist[(series, _norm(m["label"]))].append((day, res[m["ticker"]] == "yes"))
        for k in hist:
            hist[k].sort()
        out2 = []
        nomatch = 0
        for e in ep:
            series = "KXNCAAMBGAME" if e["league"] == "College basketball" else "KXNCAAWBGAME"
            day = str(e["game_date"])[:10]
            cands = mk.get((series, day), []) + mk.get((series, (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()), [])
            hm = [m for m in cands if same(m["label"], e["home"])]
            am = [m for m in cands if same(m["label"], e["away"])]
            if not hm or not am or e["home_prob"] is None:
                nomatch += 1; continue
            for m, p in ((hm[0], e["home_prob"]), (am[0], 1 - e["home_prob"])):
                st = starts.get(m["ticker"])
                q = "SELECT yes_ask, volume, fetched_at FROM market_snapshots WHERE ticker=?" + (" AND fetched_at < ?" if st else "") + " ORDER BY fetched_at DESC LIMIT 1"
                s = db.q(q, (m["ticker"], st) if st else (m["ticker"],))
                if not s or s[0]["yes_ask"] is None or not (0.03 <= s[0]["yes_ask"] <= 0.97):
                    continue
                ask = s[0]["yes_ask"]
                fee = taker_fee_total(ask, 1, 0.07)
                gap = p - ask - fee
                r_ = res.get(m["ticker"])
                if r_ not in ("yes", "no"):
                    continue
                h = [w for d, w in hist.get((series, _norm(m["label"])), []) if d < day][-10:]
                form = (sum(h) / len(h)) if len(h) >= 5 else None
                out2.append({"series": series, "gap": gap, "p": p, "ask": ask, "won": r_ == "yes",
                             "vol": s[0]["volume"] or 0, "form": form, "n_hist": len(h)})
        P("2 matched team-sides", len(out2), "unmatched games", nomatch)
        vols = sorted(x["vol"] for x in out2)
        vmed = vols[len(vols) // 2] if vols else 0
        P("2 volume median", vmed)
        def agg2(name, xs):
            if not xs:
                return
            n = len(xs); w = sum(x["won"] for x in xs); exp = sum(x["p"] for x in xs)
            pnl = sum((1 - x["ask"] if x["won"] else -x["ask"]) - taker_fee_total(x["ask"], 1, 0.07) for x in xs)
            mexp = sum(x["ask"] for x in xs)
            P("  %-48s n=%4d won=%4d espn_exp=%6.1f price_exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, exp, mexp, pnl, 100 * pnl / n))
        for series in ("KXNCAAMBGAME", "KXNCAAWBGAME", "ALL"):
            S = [x for x in out2 if series == "ALL" or x["series"] == series]
            P("== 2 " + series)
            agg2("every side (buy at price)", S)
            for lo, nm in ((0.05, "ESPN 5+ pts above price after fee"), (0.02, "ESPN 2+ pts above"), (-1, "")):
                pass
            agg2("ESPN 5+ above after fee", [x for x in S if x["gap"] >= 0.05])
            agg2("ESPN 2-5 above", [x for x in S if 0.02 <= x["gap"] < 0.05])
            agg2("ESPN within 2", [x for x in S if -0.02 < x["gap"] < 0.02])
            agg2("ESPN 5+ below (price higher)", [x for x in S if x["gap"] <= -0.05])
            agg2("5+ above, busier market", [x for x in S if x["gap"] >= 0.05 and x["vol"] >= vmed])
            agg2("5+ above, quieter market", [x for x in S if x["gap"] >= 0.05 and x["vol"] < vmed])
            agg2("5+ above, form 7+/10", [x for x in S if x["gap"] >= 0.05 and x["form"] is not None and x["form"] >= 0.7])
            agg2("5+ above, form under 5/10", [x for x in S if x["gap"] >= 0.05 and x["form"] is not None and x["form"] < 0.5])
            agg2("5+ above, form unknown", [x for x in S if x["gap"] >= 0.05 and x["form"] is None])
            # calibration: ESPN vs price
            if S:
                bs_e = statistics.mean((x["p"] - x["won"]) ** 2 for x in S)
                bs_m = statistics.mean((x["ask"] - x["won"]) ** 2 for x in S)
                P("  brier espn %.4f price %.4f" % (bs_e, bs_m))
    except Exception:
        import traceback
        P("2 ERR", traceback.format_exc()[-800:])
    # ===== 3. ESPN live structure (keys only)
    try:
        from .http import Http
        from .sources import espn
        h = Http(user_agent="kalshi-weather-check")
        for sport in ("basketball/nba", "basketball/mens-college-basketball"):
            b = espn.scoreboard(h, sport, dates="20261218", limit=50)
            ev = (b.get("events") or [])[:1]
            if not ev:
                P("3", sport, "no events"); continue
            comp = (ev[0].get("competitions") or [{}])[0]
            P("3", sport, "scoreboard comp keys", sorted(comp.keys()), "situation", json.dumps(comp.get("situation"))[:300])
            s = espn.summary(h, sport, ev[0]["id"])
            P("3", sport, "summary keys", sorted(s.keys()))
            bt = ((s.get("boxscore") or {}).get("teams") or [{}])[0]
            P("3", sport, "team stat names", [x.get("name") for x in bt.get("statistics") or []][:40])
            pl = s.get("plays") or []
            P("3", sport, "plays", len(pl), "play keys", sorted((pl[-1] if pl else {}).keys()), "types", json.dumps(Counter((p.get("type") or {}).get("text") for p in pl).most_common(25)))
            P("3", sport, "winprob n", len(s.get("winprobability") or []), "sample", json.dumps((s.get("winprobability") or [{}])[-1])[:200])
            hd = ((s.get("header") or {}).get("competitions") or [{}])[0]
            P("3", sport, "header comp keys", sorted(hd.keys()), "competitor keys", sorted(((hd.get("competitors") or [{}])[0]).keys()))
    except Exception:
        import traceback
        P("3 ERR", traceback.format_exc()[-800:])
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
