"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAkxkPVosV1Fq7D/mO9m3S
8xyEKEhoAVpwHiSaCFxwNfBqrDScm9cXTz7GUnnqvnGCTYQfLoa4/nr9nN6mMl2S
JLbCDYEy5hsOSIwq8psK06Jb00DTD2u/j7NTA28qhGdQfPKD4V3vp8IUhtaaE+6n
RAbj9w4LgdlXtCcRbb1DACeVh/g52/JIAThDmHW2cdby8famLg/wMso7dq32ahDN
K4GS1aPwl2Q9gNV0qjvJIeW8ZnpJttDlNVoribe40mE/joIPds8YPgfS40URaHYo
41hpuPdzq3Xpi/36KqLfXJlqGZd7LovJHwma1QPSCw4ApX3a4O4pIpV5gXMrDjRI
pfYOzYi234UNKCr5v89ufhz1lROXIoy5mZhfe2EdOEhGL6/0rXhCLj4HN8UKhPUk
vkEbu1h61/4QxsjL/eOBe4/m6iBY10ZVD9aMQUoK77auxBoC1COlKWMysBAdMVmu
G6gZLQeq2FgQ8HHTY7IHNFmmeNyBd23n1lhbrDZsEKcXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json, time
    from datetime import datetime, timedelta, timezone
    out = ["START"]
    def ts(s):
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    try:
        from .ingame import EDGE, _fee
        from .kinds import same_market
        rows = [dict(r) for r in db.q("""SELECT s.*, t.result FROM ingame_snaps s LEFT JOIN settlements t
                                          ON t.ticker=s.ticker ORDER BY s.snapped_at""")]
        out.append("NSNAPS %d" % len(rows))
        tks = sorted({r["ticker"] for r in rows})
        # saved price history to estimate how old the price behind each snap was
        ms, ev = {}, {}
        for i in range(0, len(tks), 400):
            ch = tks + [same_market(t) for t in tks]
        allt = sorted(set(tks + [same_market(t) for t in tks]))
        for i in range(0, len(allt), 300):
            ch = allt[i:i+300]; q = ",".join("?" * len(ch))
            for r in db.q(f"SELECT ticker, fetched_at FROM market_snapshots WHERE ticker IN ({q})", ch):
                ms.setdefault(r["ticker"], []).append(r["fetched_at"])
            for r in db.q(f"SELECT ticker, evaluated_at FROM evaluations WHERE ticker IN ({q}) AND evaluated_at>'2026-12-10'", ch):
                ev.setdefault(r["ticker"], []).append(r["evaluated_at"])
        for d in (ms, ev):
            for k in d: d[k].sort()
        import bisect
        def last_before(lst, t):
            if not lst: return None
            i = bisect.bisect_right(lst, t)
            return lst[i-1] if i else None
        for r in rows:
            src, age = None, None
            for tk in (r["ticker"], same_market(r["ticker"])):
                a = last_before(ms.get(tk), r["snapped_at"])
                if a and (ts(r["snapped_at"]) - ts(a)) <= timedelta(minutes=90):
                    src, age = "snap", (ts(r["snapped_at"]) - ts(a)).total_seconds() / 60; break
            if src is None:
                for tk in (r["ticker"], same_market(r["ticker"])):
                    a = last_before(ev.get(tk), r["snapped_at"])
                    if a and (ts(r["snapped_at"]) - ts(a)) <= timedelta(minutes=90):
                        src, age = "eval_or_mark", (ts(r["snapped_at"]) - ts(a)).total_seconds() / 60; break
            r["psrc"], r["page"] = src, (round(age, 1) if age is not None else None)
        # first moment each market/side cleared the edge (same as ingame.stats)
        first = {}
        for r in rows:
            cy = r["chance_yes"]
            for buy, ch, cost in (("yes", cy, r["yes_ask"]), ("no", 1 - cy if cy is not None else None,
                                   1 - r["yes_bid"] if r["yes_bid"] is not None else None)):
                if ch is None or cost is None or not (0.02 <= cost <= 0.98): continue
                if ch - cost - _fee(cost) < EDGE or (r["ticker"], buy) in first: continue
                first[(r["ticker"], buy)] = (r["snapped_at"], cost)
        out.append("NFIRST %d" % len(first))
        # Kalshi's real 1-minute prices at each first-edge moment
        from .http import Http
        from .sources.kalshi import KalshiClient
        k = KalshiClient(Http("kalshi-weather-personal/0.1"), cfg["kalshi"]["base_urls"])
        cand, errs, t0 = {}, {}, time.time()
        for (tk, buy), (at, cost) in sorted(first.items(), key=lambda x: x[1][0]):
            if time.time() - t0 > 420: errs["time"] = errs.get("time", 0) + 1; continue
            key = tk
            if key in cand: continue
            real = same_market(tk); ser = real.split("-")[0]
            t = int(ts(at).timestamp())
            got = None
            for path in (f"/series/{ser}/markets/{real}/candlesticks", f"/historical/markets/{real}/candlesticks"):
                try:
                    d = k._get(path, {"start_ts": t - 4800, "end_ts": t + 4800, "period_interval": 1})
                    cs = d.get("candlesticks") or []
                    if cs:
                        got = []
                        for c in cs:
                            def cl(x):
                                x = c.get(x) or {}
                                v = x.get("close_dollars", x.get("close"))
                                try:
                                    v = float(v); return v / 100 if v > 1.5 else v
                                except (TypeError, ValueError): return None
                            got.append((c.get("end_period_ts"), cl("yes_bid"), cl("yes_ask"), c.get("volume") or c.get("volume_fp")))
                        break
                except Exception as e:
                    errs[type(e).__name__ + str(getattr(e, "status", ""))] = errs.get(type(e).__name__ + str(getattr(e, "status", "")), 0) + 1
            cand[key] = got
        out.append("CANDERR " + repr(errs) + " got %d of %d" % (sum(1 for v in cand.values() if v), len(cand)))
        if cand:
            ex = next((v for v in cand.values() if v), None)
            out.append("CANDEX " + repr(ex[:3] if ex else None))
        # her own bets with buy time and the game start
        bets = []
        try:
            starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        except Exception:
            starts = {}
        gs = {}
        try:
            for r in db.q("SELECT ticker, bought_at, game_start FROM bet_scores"):
                if r["game_start"]: gs[r["ticker"]] = r["game_start"]
        except Exception:
            pass
        for r in db.q("""SELECT ticker, side, price, contracts, fees, pnl, status, followed_pick, bought_at, day, label
                         FROM bet_results WHERE bought_at IS NOT NULL"""):
            d = dict(r); d["start"] = starts.get(r["ticker"]) or starts.get(same_market(r["ticker"])) or gs.get(r["ticker"])
            bets.append(d)
        out.append("NBETS %d" % len(bets))
        keep = ("ticker","side","snapped_at","kind","sport","game_id","period","secs","frac","home_score","away_score",
                "stat","have","line","chance_yes","yes_bid","yes_ask","source","result","psrc","page")
        out.append("SNAPS " + json.dumps([[r[c] for c in keep] for r in rows]))
        out.append("CAND " + json.dumps(cand))
        out.append("BETS " + json.dumps(bets))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-1500:])
    out.append("HTML x")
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
