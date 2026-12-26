"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwo/b70zwpAhHmVR8vJR7
GR87JGYkviF5artCnoJ1G1MIhwAvgxEgLg5EZGmJyRkFGOAJfVlq6L9acnQn3VRO
6JJEyFwPNRKS4OSFsKjmjnzK2+nOiGTcRJIe3ZRY5CjhxN0am1YYnvGYgLwhpHD/
zq5vsa5xr1Aex6VCy9tgEYiHZpOSHoKsldMeXl4ZgJMg3AUUO9zONkR0Oj6OBADY
2IXbuum9JJ+zRpiakcSRfhowq0TI1cW2hC0op7ns8VKCfILvwqCwjyANd7EVnhUz
y3PYAD1NLBQTNqVgqwjxfTJB2jV20Sb+i5Ns17eX2H85WCfDa+yawRFIh0YijQ2e
yhPrTnUe2AG8+jxz5oHpzbUGOvz7Tj7DMXVbFXfUJ/jugVAuhj5Qkh75GXKzpqal
/NBxCe5TRZ6rLS6kLbjm7gEddTI6oeSlsrFzcPWl6S9kCEhqyRVLkMdcxB4eh+2l
9xu1puvs2jx4Ha8lzhQQ2Qw0hx/ruiUSK18LAQxlDshfAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        rows = db.q("SELECT * FROM bet_results")
        st = defaultdict(int)
        for r in rows:
            st[r["status"]] += 1
        P("STATUS", dict(st))
        fin = [r for r in rows if r["status"] in ("won", "lost", "sold")]
        P("FIRSTDAY", min(_game_day(r) for r in fin), "first at", min(str(r["at"]) for r in fin if "at" in r.keys() and r["at"]))
        bym = defaultdict(lambda: [0, 0.0])
        for r in fin:
            d = _game_day(r)[:7] + ("a" if _game_day(r)[8:] < "16" else "b")
            x = bym[d]; x[0] += 1; x[1] += r["pnl"] or 0
        P("BYHALFMONTH", {k: (v[0], round(v[1], 2)) for k, v in sorted(bym.items())})
        part = [r for r in rows if r["status"] == "partial"]
        pd = defaultdict(int)
        for r in part:
            pd[str(_game_day(r))[:10]] += 1
        P("PARTIAL by day", dict(sorted(pd.items())))
        for r in sorted(part, key=lambda r: str(r["at"]))[-30:]:
            P("PART", _game_day(r), (r["label"] or "")[:50], r["side"], r["contracts"], str(r["at"])[:16])
        P("PROBLEMS", [dict(r) for r in db.q("SELECT * FROM bet_problems")][:10])
        P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    except Exception:
        P("ERR", traceback.format_exc()[-800:])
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
