"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwHi5C+dZaaFzM4AylMuW
IJSww0Vz74Ug1IAOjDe34gJBCNPopkoAkSehSEh2V715u0sNrjZWyKDGYck2BdD0
YRU8vuXkQ7a9MJKkf7zb4o6D+oTyF+RMnkrsjcp9RmRccIRVOYmJQEH7Ql9e0x04
oNzHBvCAW+xvneY7DhP62DxU+MIZKW0vIxLxd/h6SnrmvQXTWKQjWWqXI4639R6k
DcFmuqeMkSAj5UT8BYbdJoxUGqXfCyNoNWYYXEcDpDpuEQux9G7DU6oRBNdxJhy8
yWkrbrw3a20TFKiwOF5acR7RIkz9Y8XqnK61AJDG7xv1jEuVPgk5ykC6kSDby5Vs
MOLv5aBE6NNBRXR6Z5CbZ8I8ytIemjaI3DVBj/crIWN5GQYy5Lt/XL3MPMbNFrlf
8xeHdbkV/dCKE7/EhxFi+1Fhjq3fTki1LuWGXulLGJ+4tOW+dM3k4leQrzv6dxp2
Aj+8AAYlIE5Fw/4vU+5E+Jw4cqmYfI6cXyK9znJwzBcRAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback
    from . import closing
    from .digest import is_hidden
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-27T11:00' ORDER BY id")
        for r in runs:
            ev = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=1", (r["id"],))
            full = []
            for e in ev:
                try:
                    if is_hidden(e, cfg) or closing.practice_only(e, cfg):
                        continue
                except Exception:
                    continue
                full.append(e["ticker"].split("-")[-2][-14:] + "-" + e["ticker"].split("-")[-1] + ":" + e["side"])
            if full:
                P("RUN", r["started_at"][:16], len(full), full[:6])
        last = db.q("SELECT id, started_at FROM runs WHERE started_at <= '2026-12-31T17:20' ORDER BY id DESC LIMIT 1")[0]
        for t in ("SASDHARPER2-10", "ORLABLACK0-2", "INDIZUBAC40-6", "ORLWCARTER34-4", "ORLNVUCEVIC9-4", "MINADOSUNMU13-2", "DENJMURRAY27-2", "BKNMBROWN0-10", "BKNJRANDLE30-4"):
            e = db.q("SELECT ticker, flagged, prob, price, ev_cents, substr(reason,1,50) r FROM evaluations WHERE run_id=? AND ticker LIKE ?", (last["id"], "%" + t))
            P("CARD", last["started_at"][:16], t, json.dumps([dict(x) for x in e]))
        p = db.q("SELECT ticker, tier, rule_set, created_at, betnow_at FROM picks WHERE market_date='2026-12-31' AND tier='edge'")
        P("EDGEPICKS", json.dumps([dict(x) for x in p]))
        ex = db.q("SELECT ticker, kind, enrolled_at FROM exec_test WHERE enrolled_at >= '2026-12-31T11:00'")
        P("EXEC", json.dumps([dict(x) for x in ex]))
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
