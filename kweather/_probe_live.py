"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAikuStVQxoWdHtMlZZOLl
8hkIJJHcNY9ITuaKH9DgQHzVnfBAouUf0mBbiwfRmecp9u/wO5mHKfougvIXmwnF
P1b+PvhcR1t/Cm6IaaXpof652USmPdTdCg3WIJJQTMT/AXdxqEUNkbtTln+KGdMZ
KZArOjGDgOjSTNTh+01V8N9O9PwqD3OHJuXSl9DdoieTlcrX7urBeFKWbLuHVtVC
fULvmeuHlhWC1Ru8NHJY3YKOpdJEiYbU5zgKSABPcDlRGSSsHhjPp+qe1xNzQ89P
xrDUN4QL0y7PRiKk5qrADnGH44eg5q4hSxzBxyNrB1IbVBgqJTGqLuKe/NnllKeh
huSU+JG4YxkP4L3HHGwSLKHRU76DB5ufU/gatRt4k25pVHz4sujHeBzoBhQGY1PT
tv6iuKyTVWZUpMzi2Lh3L1dw+ruyn2CSQQ4cwldMM/sjjEchmmSgaR90sVxbihSU
Nij2TcioGGn3GGBijr3KLTM5Qz8VloWRkIqZTJf+IpBnAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json
    from .digest import _game_day
    out = ["START"]
    for r in db.q("SELECT * FROM bet_results WHERE graded_at >= '2026-12-30T11:30' AND status IN ('won','lost','sold')"):
        if _game_day(r) == "2026-12-29":
            out.append("LATE " + json.dumps({k: r[k] for k in ("label", "ticker", "kind", "status", "pnl", "price", "contracts", "day", "at", "bought_at", "followed_pick")}))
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
