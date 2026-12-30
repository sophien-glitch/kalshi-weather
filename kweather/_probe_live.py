"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxhGOyYYV0PIxo+Z1e5Vq
/Ar+2ZaEms8wMKveaxKKDNdFBgQMFoP/H2ceXQmwkqACif+w5LhLUkQZ2vw3tpbk
+d5s8BcuA/9qbvSMQ+pi3AWMvGx/reXGxAhX06m3qhgajsAdFG36Tu7ynqPjwL6g
u5nDPWOYolLxyJGlNuluqkNGCz7n7XNmXqu8Mhbwyg6g5OPLG+3qAPiU0hM7Wno1
uoFXe2DbmAg5khBKGXbOBlBmIZqhYLKEsOvkft4yS/5rbb74aF/l5rlestR0DAqD
r2F1n0DsiJJ+YBMDFzhA0j5sLQd6vAxRsEjAOaYw0an+vS1BKEs8rQUrLaCbvBam
LHdKkrcxufw28ZKAyisqdxn74dkVCZguK28Bfk4pp6JX2Cob2TLoFmDAqPfRbFEm
Rpgsn6+k+P/ok87u0An0dvqpHr/SMTCRjiNxHIqiR3COUFAJq4aHB5FzI4kTF6xd
wJOaV8VBH6YWLLHuMg8N+x3ltFL4euB8ISkSPV1Ly4URAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        for name in ("Curry", "Melton", "Eason", "Jaylen Brown", "Brooks", "Barnes", "Quickley", "Cunningham", "Duren", "Collins"):
            rows = db.q("""SELECT source, posted, player, team_name, status, note FROM injury_reports
                           WHERE league='NBA' AND player LIKE ? AND fetched_at=(SELECT MAX(fetched_at) FROM injury_reports WHERE league='NBA')""", ("%" + name + "%",))
            P("INJ", name, json.dumps([dict(r) for r in rows]))
    except Exception:
        P("INJERR", traceback.format_exc()[-500:])
    try:
        rows = db.q("SELECT label, ticker, side, price, contracts, status FROM bet_results WHERE status='open' OR status IS NULL")
        P("OPEN", json.dumps([dict(r) for r in rows]))
        from .gameday import load
        d = load(db) or {}
        P("GDBETS", json.dumps([{k: b.get(k) for k in ("tk", "side", "name", "price", "n", "game") if k in b} for b in d.get("bets") or []])[:4000])
    except Exception:
        P("OPENERR", traceback.format_exc()[-500:])
    try:
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        P("HTML " + open(p).read().replace("\n", " "))
    except Exception:
        P("HTMLERR", traceback.format_exc()[-500:])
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
