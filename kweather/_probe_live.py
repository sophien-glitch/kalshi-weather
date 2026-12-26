"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAv/s8HPDqd8hEf2411MZV
HGPx8rj1rN8UUz1xh0JofoQiGGa+malu0FWkDA1b9+55ymevhp/FhM0Xo9tkOwXc
FWFOX/cdeoAn586/LUKJXzibdlm51Wb7dgnXFXasJEE2vdtk4P9H10rWTBfHY9mg
pZrTTN3O9AcAOp4P/h3TjO7YbHZ2FsW5lepdBT/jPNRPOY5uvg8pTV8g3FMf2Dhf
i4d90R36aQlBe0oVJtLDEzQl8y3WpOGDF+mFZt2exznLICOuddiBI8xLBs6Y+9kv
j64rtM4cdliQtL5yRSYpmkSYJCdmwF1Pp0IK6wtFqMcF8on6SWH7q97R4pkVEYxu
mUXiADOsTVxK9CGqOlOHepp7GYeTP1AcCw6fhWaBTX6Gk3wSv7Fbc0c/z1ksPr8H
IJcJoRQVq+2nl3QmnpZh7XOhYFX7XQa9JOznqKfO5s+qmm+BvcSan619Az8IhKBS
5Nh0NTuu9Sm3CXdGreTqj3FWO+RiFvbNbLjRugVE4ugbAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback
    from . import digest
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        P("READS", [(r["league"], r["f"], r["n"]) for r in db.q("SELECT league, fetched_at f, COUNT(*) n FROM props_lines WHERE fetched_at >= '2026-12-26T14' GROUP BY league, fetched_at ORDER BY f")])
        P("META", [dict(r) for r in db.q("SELECT * FROM sports_meta WHERE name LIKE '%props%'")])
        rid = db.q("SELECT MAX(run_id) r FROM evaluations")[0]["r"]
        P("RUN", rid, db.q("SELECT MIN(evaluated_at) a FROM evaluations WHERE run_id=?", (rid,))[0]["a"])
        P("ODDSAT", [(r["odds_at"], r["n"]) for r in db.q("SELECT odds_at, COUNT(*) n FROM evaluations WHERE run_id=? AND flagged IN (1,2) GROUP BY odds_at", (rid,))])
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        P("ODDSBY", re.findall(r"data-oddsby='(\d+)'", h)[:30])
        P("STARTS", re.findall(r"data-start='(\d+)'", h)[:10])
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
