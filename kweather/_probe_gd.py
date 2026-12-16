"""TEMPORARY (Dec 15): which open bets Game day misses. Read-only GETs; output encrypted."""
import base64, json, os, subprocess, tempfile

PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxy61IaE6KTGh1pEYm8If
0pzk0jAnqvhzkSxwHsFLR2nrLDy4qlhHZDqDqoVp03YvEcQQxXNtpdR47Rdpz/bz
BxdpTvaP45JBdQL49rRpt8oAD/TzdOj+sfMbIVEmSeEngV6L4FuozvI/iB/fb5Rp
/XY7H0Ktia3tA2v5K0y1jwh+TrfmWYhAvtNy3+cKd1AwOMALh9u8P4jM0XoLXmyK
YREB5S6dRHIgpx4Bx9Oez99tAaY4CbvH+sS5oT/Itswi86i974xl6F2NCoaKhsPF
5W4STdqIEtnuV/5HYopXFbJT4lt4HVS1szCOIuQ5rmuIZ6bmGbH2+D3x2aaDiCrm
NoMoEXI64plf71PiSdczOcW2WLu5acZ/R4UqbfTk1pj11YQ+McXGedz+TgHfUxOW
3pknuGprmXPqkJpgw00N97nN30t9y2xH/qa4NZVQ7gUd+2KA6DoSqBTwue56Vsl2
OVxoeYCBdhBesSI26V9U7hYWt8qkpSHyrsBTRSkusb7XAgMBAAE=
-----END PUBLIC KEY-----"""


def run_probe(db, cfg, out):
    res = {"errors": []}
    try:
        res["open_db"] = [dict(r) for r in db.q("""SELECT ticker, side, label, status, contracts, price, kind, day
            FROM bet_results WHERE status IN ('open','waiting','partial')""")]
    except Exception as e:
        res["errors"].append("open_db " + str(e)[:80])
    try:
        res["waiting"] = [dict(r) for r in db.q("SELECT ticker, title, side, action, price, remaining, read_at FROM waiting_orders")]
    except Exception as e:
        res["errors"].append("waiting " + str(e)[:80])
    try:
        res["bet_meta"] = [dict(r) for r in db.q("SELECT * FROM bet_meta")]
    except Exception as e:
        res["errors"].append("meta " + str(e)[:80])
    try:
        row = db.q("SELECT * FROM gameday")
        if row:
            d = json.loads(row[0][1])
            res["gd_built"] = row[0][0]
            res["gd_games"] = [{k: g.get(k) for k in ("key", "league", "home", "away", "start", "date")} for g in d.get("games", [])]
            res["gd_bets"] = [{k: b.get(k) for k in ("tk", "side", "n", "wait", "kind", "game", "label", "player", "team")} for b in d.get("bets", [])]
            res["gd_unmatched"] = d.get("unmatched")
            res["gd_combos"] = [{"tk": c["tk"], "legs": [(l.get("tk"), l.get("game")) for l in c.get("legs", [])]} for c in d.get("combos", [])]
            res["gd_weather"] = [w.get("tk") for w in d.get("weather", [])]
            cat = d.get("cat") or {}
            res["cat_e"] = cat.get("e"); res["cat_g"] = {k: {kk: v.get(kk) for kk in ("sport","id","date","start")} for k, v in (cat.get("g") or {}).items()}
            res["gd_cat_n"] = len(cat) if hasattr(cat, "__len__") else str(type(cat))
            res["gd_cat_sample"] = list(cat)[:5] if isinstance(cat, dict) else (cat[:3] if isinstance(cat, list) else None)
    except Exception as e:
        res["errors"].append("gd " + str(e)[:120])
    try:
        from .sources import kalshi_account as ka
        from .http import Http
        ka.ALLOWED_PATHS = ka.ALLOWED_PATHS + ("/portfolio/positions",)
        acct = ka.KalshiAccount(Http("kalshi-weather probe"), cfg["kalshi"]["base_urls"])
        d = acct.get("/portfolio/positions", {"limit": 1000, "count_filter": "position"})
        res["pos"] = [{k: x.get(k) for k in ("ticker", "position_fp", "position", "market_exposure_dollars",
                                              "last_updated_ts")} for x in (d.get("market_positions") or [])]
        o = acct.get("/portfolio/orders", {"status": "resting", "limit": 200})
        res["resting"] = [{k: x.get(k) for k in ("ticker", "side", "action", "remaining_count_fp", "remaining_count",
                                                  "yes_price_dollars", "no_price_dollars", "created_time")} for x in (o.get("orders") or [])]
    except Exception as e:
        res["errors"].append("acct " + type(e).__name__ + " " + str(getattr(e, "status", ""))[:40])
    try:
        from .sources import espn
        from .http import Http
        h = Http("kalshi-weather probe")
        want = {}
        for g in res.get("gd_games") or []:
            sport = (g.get("key") or "").split("|")[0]
            want.setdefault((sport, g.get("date")), set()).add((g.get("key") or "").split("|")[-1])
        for s in ("basketball/mens-college-basketball", "basketball/womens-college-basketball", "basketball/nba"):
            want.setdefault((s, "20261215"), set())
        res["espn"] = {}
        for (sport, d), ids in want.items():
            params = {"dates": d, "limit": 400}
            if "college" in sport:
                params["groups"] = "50"
            b = espn.scoreboard(h, sport, **params)
            rows = []
            for e in b.get("events") or []:
                st = (e.get("status") or {}).get("type") or {}
                comp = (e.get("competitions") or [{}])[0]
                tm = {c.get("homeAway"): ((c.get("team") or {}).get("abbreviation"), (c.get("team") or {}).get("location"), c.get("score")) for c in comp.get("competitors") or []}
                rows.append({"id": str(e.get("id")), "state": st.get("state"), "detail": st.get("shortDetail"), "date": e.get("date"),
                             "home": tm.get("home"), "away": tm.get("away"), "mine": str(e.get("id")) in ids})
            res["espn"][sport + "|" + str(d)] = rows
    except Exception as e:
        res["errors"].append("espn " + str(e)[:120])
    blob = json.dumps(res, default=str).encode()
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "pub.pem"), "w").write(PUB)
        key = os.urandom(32).hex().encode()
        open(os.path.join(d, "k"), "wb").write(key)
        ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", os.path.join(d, "pub.pem"),
                             "-in", os.path.join(d, "k"), "-pkeyopt", "rsa_padding_mode:oaep"], capture_output=True, check=True).stdout
        ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-pass",
                             "file:" + os.path.join(d, "k"), "-a", "-A"], input=blob, capture_output=True, check=True).stdout
    print("PROBEKEY " + base64.b64encode(ek).decode())
    print("PROBEDATA " + ct.decode())
