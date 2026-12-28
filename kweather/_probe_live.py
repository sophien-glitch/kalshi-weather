"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvCSi//JFBYkqMOhAZ1zB
lvxsqx4RKKebfVJ6Xwkuw+AqRFOY5Z9x85NF/gV9jEwjjm2lYwG2ZxvdVHo599dG
bU5vdd3/65FMeyg213lKFtIVq/qd8Ylg0qrIqDcwjo/IYDq4Rl1Ujl36DIu5P+2v
jO5rzFgq7sXDK2i5NJkhbV3ZFdoAvLnjawlhQziivu+WR9flwyt9SmtLbedpgNtR
rPr/iAGKoeONe/y5OOkQy0jl3ZAunUqrKeBvww8na+Btjvc6WXGl/BpKkGbtmIPk
Eh2Geg6I2C74WUJ2cI25PGbfrwzAj3u6pjkq+DHEYEUZ6A6RqAjL2h8Q50QWFPIc
ZGYXpRmN/36m5Dv0H0YIK5l+x1APNm8QpACTTnd86f4Qdqafox8USwW4MjNX8ZmT
VX2p6IyQqS9is8p+PYjJglv/D399/llG5YQUASx/9TXS53IN7FejeYLFdaWmS2e/
7s8eis3/KN75LacNoC+oYI+QfUNwr+P70jZb3lzgnKTFAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    try:
        runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-28T18:30' ORDER BY id")
        ids = [r["id"] for r in runs]
        out.append("RUNS " + json.dumps([[r["id"], r["started_at"][11:16]] for r in runs]))
        out.append("CFG " + json.dumps({k: cfg["picks"].get(k) for k in cfg["picks"] if not isinstance(cfg["picks"][k], (dict, list))}))
        from .betnow import max_price_cents
        rows = db.q("""SELECT * FROM picks WHERE market_date='2026-12-28' AND category IN ('props','sports')
                       AND last_flagged_at >= '2026-12-28T18:30' AND tier IS NOT 'smaller' ORDER BY ticker""")
        for p in rows:
            try:
                mx = max_price_cents(float(p["prob"]), cfg)
            except Exception as e:
                mx = str(e)[:40]
            out.append("PICK " + json.dumps({"lab": (p["label"] or "")[:70], "side": p["side"], "tier": p["tier"],
                "prob": p["prob"], "price": p["price"], "ev": p["ev_cents"], "avail": p["contracts_available"],
                "lastf": (p["last_flagged_at"] or "")[11:16], "max": mx, "res": p["result"]}))
            ev = db.q(f"""SELECT run_id, evaluated_at, flagged, prob, price, fee, ev_cents, contracts_available, skip_reason, reason
                         FROM evaluations WHERE ticker=? AND side=? AND run_id IN ({','.join('?'*len(ids))}) ORDER BY run_id""",
                      (p["ticker"], p["side"], *ids))
            for e in ev:
                out.append("  E " + json.dumps([e["run_id"], (e["evaluated_at"] or "")[11:16], e["flagged"], e["prob"], e["price"],
                    round(e["ev_cents"] or 0, 2), e["contracts_available"], (e["skip_reason"] or "")[:160], (e["reason"] or "")[:160]]))
        from .gameday import load
        d = load(db) or {}
        out.append("GDBUILT " + str(d.get("built_at")))
        for k, g in (d.get("games") or {}).items() if isinstance(d.get("games"), dict) else []:
            if "Hampshire" in json.dumps(g) or "Stonehill" in json.dumps(g):
                out.append("GAME " + k + " " + json.dumps(g)[:1500])
        out.append("GDKEYS " + json.dumps(list(d.keys())))
        for k, v in d.items():
            if "Hampshire" in json.dumps(v, default=str):
                s = json.dumps(v, default=str); i = s.find("Hampshire")
                out.append("GDHIT " + k + " " + s[max(0, i - 900):i + 900])
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
