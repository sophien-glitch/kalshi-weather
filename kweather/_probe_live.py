"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4aNEzJTi1rHfbYaYkzXc
nLvYSqVc8ZsTdR39H4Tzx+XQNjBPHAn7LnSvMjH3qbpQf88B1M+8uGk1XM//QfQ3
D0J3LChsNmrxa0quhcdZ5zHZ4R3n8F+YSHSVfAgkHD5XjC1W8qSDD60w8R2ltqUp
hhkqvZwp08whZzUWjLUITLEGWUa/tiLmugGwEbakVRGMwZ2zXXSwJf87aqX1EfMx
RG3/kz2ovYuYpG6o9GUO+gv13yQWIlGRXJMAVgPuDOGmdZQPBbfISHTuN7aM+WFU
Op2zA+NI6HnpA2vUwYjbVOfat3NagSCufsyJznYuvpKl8v+KtFSuVHQd/yz7vLvh
YoRhlGPRy4yYmlfazr/HoLYroCDGQn0ybkaEXG2sQaVj2pLiXK59Lzglgyj/lbvU
5HdsIHm8dfpof6YbExI3x2m4HV+QXE1njwWDAZjp7xDJVf+rpbNDRCcSC6DDaEJ+
LNn4hH+qzPgZ43QvdIaE90+a4Wggs8SO3wPR/33FWRiLAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json
    from collections import defaultdict
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    for r in db.q("""SELECT created_at, last_flagged_at, ticker, label, side, prob, price, ev_cents, stake, odds_at, result
                     FROM picks WHERE (label LIKE '%Anderson%' OR label LIKE '%Grant Williams%') AND market_date >= '2026-12-19'"""):
        P("PICK", json.dumps(dict(r)))
    try:
        from .close_line import average_ratio
        for r in db.q("SELECT * FROM picks WHERE label LIKE '%Anderson%' AND market_date >= '2026-12-19'"):
            P("ratio", average_ratio(db, r, cfg) if True else None)
    except Exception as e:
        P("ratio err", type(e).__name__, str(e)[:200])
    P("ODDS reads today", json.dumps([r["odds_at"] for r in db.q(
        "SELECT DISTINCT odds_at FROM evaluations WHERE ticker LIKE 'KXNBA%' AND odds_at >= '2026-12-18T12' ORDER BY 1")]))
    from .fees import taker_fee_total
    bands = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for r in db.q("""SELECT price, result FROM picks WHERE ticker LIKE 'KXNBAPTS%' AND side='yes'
                     AND result IN ('won','lost') AND market_date >= '2026-11-20'"""):
        p = r["price"]
        b = "under 20c" if p < .2 else "20-35c" if p < .35 else "35-50c" if p < .5 else "50-70c" if p < .7 else "70c+"
        x = bands[b]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += p
        x[3] += (1 - p if r["result"] == "won" else -p) - taker_fee_total(p, 1, 0.07)
    for b in ("under 20c", "20-35c", "35-50c", "50-70c", "70c+"):
        n, w, e, pnl = bands[b]
        P("PTSYES %-10s n=%4d won=%4d price_exp=%6.1f pnl=%+7.2f" % (b, n, w, e, pnl))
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
