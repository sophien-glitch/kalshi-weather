"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA5j4Fszeqp/9brE0wCC76
AY+3EHAh9q8L2ETxeMZlRuUdKKSHaso9TUXCncOlju1cbFLl7qVIOKuW+leNoDsU
tFTme3W080ZUI12YcrzNiHUTR8zXgmk8snz+NYHiFvxXBg+d1945vszGFoEZrmeL
34RW3nYzGjquAtNN1QWbl2mbTPMatBssNcQiU1Ruq02ifWet5OOpFhR6vA0JnWKk
IGK6/adOFYeLocuHS1FHItsrp/FpPZWkZbVIEvzAxzwUQKMgf1IV1R5PAWv3v/54
PrkuPlZnt/eWTplvIqBzPCbR52s5hQxBhARu4/y2yB2QoxDZ1nfhNXxJujyjoRBc
CluRMgoXkh2UMEZrUmfMKazVZOvyXLNPMOQguXrTerdliGurpcd3B3o0re+pYVQD
S6doY7JnF1KZ53/sfp/7vW9WukwZgiDy8K06O3Z9Y9PWZa4F5HjopJSiwTT+8TVh
1iWEs9ZnC9m2zZMkI8eKZkTOS2KzeR4x+X5an6yo7F41AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    out = ["START"]
    try:
        from .gameday import game_key
        rows = db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE '%26DEC27%' OR ticker LIKE '%26DEC28%'")
        by = defaultdict(list)
        for r in rows:
            k = game_key(r["ticker"])
            if k: by[k].append((str(r["start"])[:19], r["ticker"]))
        out.append("NGAMES %d NROWS %d" % (len(by), len(rows)))
        for k in sorted(by):
            v = sorted(by[k]); starts = sorted({s for s, _ in v})
            if len(starts) > 1:
                cnt = defaultdict(int)
                for s, t in v: cnt[s] += 1
                ex = {s: [t for ss, t in v if ss == s][:2] for s in starts[:3]}
                out.append("MULTI %s %s %s" % (k, dict(cnt), ex))
        for k in sorted(by):
            if "PHILAC" in k:
                out.append("PHILAC " + repr(sorted({(s, t.split('-')[0]) for s, t in by[k]})[:20]))
        # where did the early start come from? evaluations / picks around
        r = db.q("SELECT ticker, start FROM market_starts WHERE ticker LIKE '%26DEC27PHILAC%' ORDER BY start LIMIT 3")
        out.append("EARLIEST " + repr([tuple(x) for x in r]))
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
