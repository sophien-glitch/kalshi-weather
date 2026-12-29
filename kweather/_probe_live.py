"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1Uc8yWIJ4Iqz9LKQi+O4
tLC+hEZtRwWD3i+pKH/RltFFuBtP8l+nrg5bZK0mWoNykfNc+i+8Vj8M7H14IOLT
xJJ5IVmPPT4q5nmaVZfP5WB2OJKlDWhuU782/1CVsN3U8WpmzDScF4mqICfY1x38
Fza9Gnqmq15BjA2ZqHFZebk5RmlhYLcNcsVsMEwCZymSpdNrLGRljRI7X+LE9GxO
8r3wDvKlcDMVbrR0YWsWdpuJFIC/KlzNxsPpVFTlPj/Op7dbLCoz/FJ/4LQDkgbO
iOb5Bam/MTzPlFey8XaTiLX2miGTWT36JWVC4RAPk8NRW83jCm8Q3/7aXAfgDhw7
7DIlO3+US61CvW4SiKE2WexsGEAKLbDufTbhdRKYOB4FM7L3foPkoSMIu4iz4Tjl
Dia299ru/BxoJalSlYuISYIrs6QlVKcHgEtece/ZyHpq0lNCejeLDWPwlsKD66DC
uZEdSwBky09HRunvlr5gjG4sMNloNyZQfUSHrjKSR+nfAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        rows = db.q("""SELECT kind, followed_pick, COUNT(*) n, SUM(pnl) p, SUM(price*contracts) paid, MIN(bought_at) a, MAX(bought_at) b
                       FROM bet_results WHERE ABS(contracts - ROUND(contracts)) > 0.001 GROUP BY kind, followed_pick""")
        P("FRACKIND", json.dumps([dict(r) for r in rows]))
        rows = db.q("""SELECT label, price, contracts, pnl, kind, bought_at FROM bet_results WHERE ABS(contracts - ROUND(contracts)) > 0.001 AND (kind IS NULL OR kind<>'combo') ORDER BY bought_at""")
        P("NONCOMBO", len(rows), json.dumps([dict(r) for r in rows][:25]))
        cols = [r["name"] for r in db.q("PRAGMA table_info(raw_responses)")]
        P("RAWCOLS", cols)
        src = [c for c in cols if c in ("source", "url", "endpoint", "kind")]
        if src:
            P("RAWSRC", json.dumps([dict(r) for r in db.q(f"SELECT {src[0]} s, COUNT(*) n FROM raw_responses GROUP BY {src[0]} ORDER BY n DESC LIMIT 30")]))
    except Exception:
        P("ERR", traceback.format_exc()[-700:])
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
