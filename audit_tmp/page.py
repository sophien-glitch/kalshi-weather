"""Temporary, read-only: builds the page from a throwaway copy of the saved data, as it is and with a
fix applied to the copy, locks both with a one-time public key and prints only the locked text.
Nothing is published or saved. Removed after use."""
import base64, contextlib, io, json, lzma, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
tmp = tempfile.mkdtemp(); P = {}
log = open(os.path.join(tmp, "log.txt"), "w+"); err = None
with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
    try:
        from kweather.config import load_config, user_agent
        from kweather.digest import write_digest
        from kweather.http import Http
        from kweather.kinds import same_market
        from kweather.sources.kalshi import KalshiClient as Kalshi, parse_market
        from kweather.storage import DB
        import kweather.sources.kalshi as K
        db, cfg = DB("data/weather.db"), load_config()
        def page(name):
            f = os.path.join(tmp, name); write_digest(db, cfg, f); P[name] = open(f).read()
        page("before.html")
        kal = Kalshi(Http(user_agent(cfg)), cfg["kalshi"]["base_urls"])
        opens = [dict(r) for r in db.q("SELECT * FROM bet_results WHERE status='open'")]
        run = db.q("SELECT id, started_at FROM runs ORDER BY id DESC LIMIT 1")[0]
        picks = [dict(r) for r in db.q("SELECT * FROM picks WHERE result IS NULL AND category='props' AND created_at >= '2026-12-25'")]
        twins = {}
        for p in picks:
            a, _, b = p["ticker"].partition("-"); twins[p["ticker"]] = a + "PROT-" + b
        live = {}
        want = [b["ticker"] for b in opens if b["ticker"]] + [t for kv in twins.items() for t in kv]
        want = list(dict.fromkeys(want))
        for i in range(0, len(want), 90):
            live.update(kal.markets_by_ticker(want[i:i + 90]))
        P["data"] = json.dumps({"run": dict(run), "opens": opens, "picks": picks, "twins": twins,
                                "live": {t: parse_market(m) for t, m in live.items()}, "raw": dict(list(live.items())[:3]),
                                "snaps": [dict(r) for r in db.q("SELECT * FROM ingame_snaps ORDER BY rowid DESC LIMIT 400")]}, default=str)
        for b in opens:
            m = live.get(b["ticker"])
            if m:
                m = parse_market(m); bid = m["yes_bid"] if b["side"] == "yes" else m["no_bid"]
                db.x("UPDATE bet_results SET bid_now=? WHERE key=?", (bid, b["key"]))
        db.commit(); page("after_bids.html")
        import kweather.waiting_practice as W
        real = W.fee_per_contract
        src = open(W.__file__).read().replace("wait_cost = r[\"limit_price\"] + fee_per_contract(r[\"limit_price\"], 10, rate)", "wait_cost = r[\"limit_price\"]")
        exec(compile(src, W.__file__, "exec"), W.__dict__)
        page("after_fee.html")
    except Exception:
        import traceback; err = traceback.format_exc(); P["err"] = err
log.flush(); log.seek(0); P["log"] = log.read()[-20000:]
x = os.path.join(tmp, "o.xz")
with lzma.open(x, "wb", preset=9) as f: f.write(json.dumps(P).encode())
key = os.urandom(32).hex(); kf = os.path.join(tmp, "k"); open(kf, "w").write(key)
subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "file:" + kf, "-in", x, "-out", x + ".enc"], check=True)
subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", "audit_tmp/pub.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", kf, "-out", kf + ".enc"], check=True)
print("KEY " + base64.b64encode(open(kf + ".enc", "rb").read()).decode())
b = base64.b64encode(open(x + ".enc", "rb").read()).decode()
for i in range(0, len(b), 8000): print("DAT " + b[i:i+8000])
print("END")
