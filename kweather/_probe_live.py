"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwEhDaP35L1cl73ysxV0c
+SesaVHbyo2tbs+cfBTYx9AjerzvOWdV1e+JdyppML2nZXnO0SnYRwQEF3uuiQIo
gl/Knns4yT9zKmoqogROmDFy6RnrEBeQf8jQuX4ho4ZHQBNiKoSQCjp7u9x0nQ5J
EL35nQPkqAmyOM7QkEWhVF/CCXMYG2Kco3WKyJ+EFibAz81y741S3PAfJxbE1ptd
9qqmsJiN0x3Du1RwAssdObLjEVDLTz7SvV7EPRg42NTWXsaSi3vIJPNW6f7S7N98
iwW9HSXObKtqz8WpR0XAPBA1RXUPjfevUftm26tnua7qrzSDe2x88TG7RBVe9S4W
bGT09VNprGMiloVNBw7O/LHApwo18SCWkvq6M4x78xJSu7jipYU6a4xYiZ6DEOiH
GSWpj/i1Ff0wL424TDA3AJYHZ1on4/Xq0xuIuQVZ5wECVkd9Jgmq9rwBD/SVhhSY
Lu5n4/Zcbf9xOg9NHqVBheydx2JUbu0KgpRct/e1/jT1AgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, time, traceback
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        for r in db.q("SELECT * FROM bet_results WHERE ticker LIKE '%MILTHERRO11-25%'"):
            P("ROW", json.dumps(dict(r), default=str))
    except Exception:
        P("ROW ERR", traceback.format_exc()[-500:])
    try:
        from .http import Http
        from .sources.kalshi_account import KalshiAccount
        acct = KalshiAccount(Http("kalshi-weather (read-only)"), cfg["kalshi"]["base_urls"])
        fills = acct.fills(time.time() - 4 * 86400)
        for f in fills:
            t = (f.get("ticker") or f.get("market_ticker") or "")
            if "MILTHERRO11-25" in t.upper():
                P("FILL", json.dumps({k: f.get(k) for k in ("action", "side", "count", "count_fp", "yes_price_dollars",
                      "no_price_dollars", "fee_cost", "is_taker", "created_time")}, default=str))
        st = acct.settlements(time.time() - 4 * 86400)
        for s in st:
            if "MILTHERRO11-25" in (s.get("ticker") or "").upper():
                P("SETTLE", json.dumps(s, default=str)[:600])
    except Exception:
        P("ACCT ERR", traceback.format_exc()[-800:])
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
