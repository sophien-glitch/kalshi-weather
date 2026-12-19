"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoo6OF1BgYiM5wkxlJtW/
eKeV2GiIT1/Ejg1xZY2RfJnuEXQe8x2d5hBrTKU0kRf2Nl8E6YXgenWSNZc1tnLC
CM0RLxPQsFm6zBdegSxr110jkrpuj64p+dO0eo7QnQn6yAmYrK+/N0v2pH11WuGY
GfzYIvAFSeF/EYHpRPs5HFfgw+FalzNbP/Z1lF0+7l0dpNa/ylTTDsZWFp4OFLXc
DKKa9BbttnAIFpwa20AqvtAITR7l9h1VW1napL+NRVzffKitJinXSdWz9bSvtV31
zn5X0/DdZNSbU4XKFbL31xhNNj+r4KdtxsFTMYVE7bI/1ze2LZMX/qVDmhpdTRWm
goSMxL2UTcNMKyvUDb7oma2eIN4HKhW0UZyQoYX5a241nxe/THZG04JepzIhmoaI
Yj6cxTcdfZJgRtSPLykQWcNCkz3d5JJLjs+RLsiLKEX4mW7XPXlBchJ3Q0a7BgIT
9zhKxl4ySv4fXFTjCaZhHArQbmMw6GFvHS/W86bQe2inAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json
    from collections import Counter
    from datetime import timedelta
    from . import started_keep as sk
    from .digest import earlier_picks
    out = []
    pick_sql = """SELECT e.*, p.price AS logged_price, p.prob AS logged_prob, p.created_at AS logged_at,
                    p.run_id AS logged_run, p.tier AS tier FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                    WHERE e.run_id=? AND """
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    runs = db.q("SELECT * FROM runs WHERE started_at >= '2026-12-18T22:30' AND started_at <= '2026-12-19T05:00' ORDER BY id")
    s = sk.settings(cfg)
    for run in runs:
        rid = run["id"]
        picks = db.q(pick_sql + "e.flagged=1", (rid,))
        earlier = earlier_picks(db, rid, picks, pick_sql)
        kept = sk.kept(db, cfg, run, earlier, starts)
        now = sk._when(run["started_at"])
        why = Counter()
        allstarted = db.q("SELECT COUNT(*) n FROM evaluations WHERE run_id=? AND skip_reason=?", (rid, sk.STARTED))[0]["n"]
        for r in earlier:
            if r.get("skip_reason") != sk.STARTED:
                why["not started reason"] += 1
                continue
            st = sk.start_of(r["ticker"], starts)
            if not st:
                why["no start"] += 1; continue
            if not (st - timedelta(minutes=10) <= now < st + timedelta(minutes=s["minutes"])):
                why["outside window"] += 1; continue
            evs = db.q("SELECT evaluated_at, prob, price, flagged, skip_reason FROM evaluations WHERE ticker=? AND side=? ORDER BY evaluated_at DESC LIMIT 40", (r["ticker"], r["side"]))
            before = [e for e in evs if (sk._when(e["evaluated_at"]) or now) <= st and e["price"] is not None]
            pre = next((e for e in before if e["skip_reason"] != sk.STARTED), None)
            if not pre:
                why["no pre eval"] += 1; continue
            if pre["flagged"] != 1:
                why["pre flagged=%s" % pre["flagged"]] += 1; continue
            mv = abs(r["price"] - before[0]["price"]) * 100
            if mv > s["cents"] + 1e-6:
                why["moved>3"] += 1; continue
            why["ok-or-ev"] += 1
        out.append("RUN %s %s picks=%d earlier=%d started_evals=%d kept=%d mins=%s why=%s" % (rid, run["started_at"], len(picks), len(earlier), allstarted, len(kept), [k["mins_in"] for k in kept], json.dumps(why)))
    # started evaluations not in earlier at all? check one late run
    if runs:
        rid = runs[-3]["id"] if len(runs) >= 3 else runs[-1]["id"]
        n_join = db.q("""SELECT COUNT(*) n FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                         WHERE e.run_id=? AND e.skip_reason=?""", (rid, sk.STARTED))[0]["n"]
        n_res = db.q("""SELECT COUNT(*) n FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                         WHERE e.run_id=? AND e.skip_reason=? AND p.result IS NULL AND e.ev_cents IS NOT NULL AND e.price>0""", (rid, sk.STARTED))[0]["n"]
        out.append("JOIN run %s started&pick=%d open&priced=%d" % (rid, n_join, n_res))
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
