"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsPCDZ/CRCrbbMWvp02dc
kOI2G/ObD10CMT5gjN9KjmzlvdrQ0jbKW4adlB22I+bXJa2jurRTNfLjyJ3RVusv
pA9XCj1v6dLhjvxG4YkFRylMrFFchmZtghwCXdy2lBjjTKMXqoGTJSXpaohF29zO
U2Z+4KR0s60/L/irVwLNa8DLnvh1wu54jy3HCg+O08SqU6/mLD0lTOZkygMtPBrn
j4nWxRlvwbZR8gJuXf2oD+pTu5RG9Qznh7JWQ5d4pgVPhp+rWZdsEpd+8hy0zD8N
m1vHkklZP+ROy8ptL2nk94GCSYb2IQ2XFcvHg97Tv+5GOE9uWMLhCYeKNbMrE3tb
Oam9EOtJy6Cf2ymP4Zk1/DgPsGnX2GJXCPhCEXVUhMh9VOgIATqR4CJAPyfnKfc8
UatBXz7SGpRrcA9Zj3wC+q/eEZzWGEBA+XS4T64mXq3KGt7zc7nwmS3ttOowC/HF
YZxqFgTSh3igo8QRTKUZYjs63S9Ol+tFzQ6olTv3JbqrAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import Counter
    out = ["START"]
    try:
        cols = [r[1] for r in db.q("PRAGMA table_info(ingame_snaps)")]
        out.append("COLS mins=%s fouls=%s" % ("mins" in cols, "fouls" in cols))
        rows = db.q("SELECT * FROM ingame_snaps WHERE snapped_at >= '2026-12-27T20:00:00'")
        rows = [dict(r) for r in rows]
        out.append("SINCE_CHANGE %d" % len(rows))
        c = Counter((r["sport"], r["kind"], r.get("mins") is not None, r.get("fouls") is not None) for r in rows)
        out.append("SPLIT " + repr(sorted(c.items())))
        nba = [r for r in rows if r["sport"] == "basketball/nba" and r["kind"] == "prop"]
        out.append("NBA_PROP %d first %s last %s" % (len(nba), min((r["snapped_at"] for r in nba), default=None), max((r["snapped_at"] for r in nba), default=None)))
        blank = [r for r in nba if r.get("mins") is None]
        out.append("NBA_BLANK %d periods %s have0 %d" % (len(blank), Counter(r["period"] for r in blank), sum(1 for r in blank if not r["have"])))
        ok = [r for r in nba if r.get("mins") is not None]
        if ok:
            out.append("RANGES mins %.1f-%.1f fouls %d-%d games %d" % (min(r["mins"] for r in ok), max(r["mins"] for r in ok), min(r["fouls"] or 0 for r in ok), max(r["fouls"] or 0 for r in ok), len({r["game_id"] for r in ok})))
        cb = [r for r in rows if r["sport"].startswith("basketball/") and r["sport"] != "basketball/nba" and r["kind"] == "prop"]
        out.append("OTHER_BB_PROP %d" % len(cb))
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
