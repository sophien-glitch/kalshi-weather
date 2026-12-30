"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApcKBJZDsZkXYWCwXH3zl
u/OVdgDmhyR1Hwi2eU2neXdvoe8+9BUVk4zEkJYvAYNREqgpdY3O+/wxegackH+y
wwbmhKKVKcn/BUFdZgievhfigkVOV1BIQaYYRyfsyjEWGgs6wnStz9niYZmM0T9v
zulh/nm1Y3yqfirIHVMbNiOZH8dYPNE+BMcNqQBoZyXF7p+h/mZ0liO+i3LWHAZ3
w1pH4qpEfYhn8iqLhvc2nEbubTTPk0cUkpU0Mu04dq5VbRw087R9eJtQKra/KXaF
ZOAWsUNPlAmrZdSKidu8vXO1zaeO2wX8ryzMPwpPLVgHi+rgHyaVctMk31eUvySl
EG27UYsg7lfniQgKmgF3LFQJfmNTcZCRCgqEHoYxmWTlQj6Z8sCZWH+4NRM2hLxG
t+R7hKwG0q7JKQk8QCMjZE825fqP/RTx+l16J0BdJUhwIClq8GU3KwbnsWCuIJx7
++Kg/uyzKwytk91/apU0/3+4bZUvuI0PtY/RH6wDbnHLAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback
    out = ["START"]
    try:
        for t in ("KXNBAREB-26DEC29BKNPOR-BKNJRANDLE30-4", "KXNBAREB-26DEC29HOULAL-HOUATHOMPSON1-4"):
            ps = db.q("SELECT id, ticker, side, price, practice_price, tier, rule_set, created_at, betnow_at, result, substr(reason,1,60) r FROM picks WHERE ticker LIKE ?", (t[:-6] + "%",))
            out.append("PICK " + json.dumps([dict(p) for p in ps]))
            ev = db.q("""SELECT e.run_id, r.started_at, e.price, e.flagged, substr(e.reason,1,40) r, e.skip_reason FROM evaluations e JOIN runs r ON r.id=e.run_id
                         WHERE e.ticker LIKE ? AND e.side='yes' AND r.started_at >= '2026-12-29T11:00' ORDER BY e.run_id""", (t[:-6] + "%",))
            out.append("EV " + json.dumps([dict(e) for e in ev]))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-500:])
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
