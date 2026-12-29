"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAj/6/cb8ESWxA+q/SjzWk
BzzCt9BYI7+QCFCFkbH9ZKaX7FLNWdXKSG3s8nWxTY0HvHg72GVvmzmWiuGXUqus
l8rv7jKDTkCjdfET2koFCsd6OAs6IhRukZCmuizFvyOd7xW9sinEukiFjBonP8eC
Efz4wwhtE3meY20CKlvRzVmXFVSiBPk2CTWDBD3baX4P4uXHcP4++TA+0o3Fk7q2
f0LjGG/rHE2ga6cdyKiyNRZix5K7QL7b6V8fc5WVxpE4cqVEDeg8gjp5YrBSLMrc
2jA9FEz1ZeQvp3o3SXU1mqOJ08TIQXzXynTldCYFU3zbb9bZjME3dsdYNd4Uh/UY
wCSaofxVIzZawBl07hKLwMHRU2CcVhIcwjiZ8Dt/1eTL4AkDU09sD4pjXoaGTML8
NdJQLk26b9WD5lXaqJCBvj4bY8v+00pVM/yFzabTtM/e66DpR0he+yPXHii4ZWa1
9SokUs8QPpaqjdodYj0gdZLG01ioXOEJ/zK8e/4A6U9JAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        for name in ("Wembanyama", "Fox", "Keldon Johnson", "Jerome", "Post", "James"):
            rows = db.q("""SELECT fetched_at, source, posted, player, team_name, status, note FROM injury_reports
                           WHERE league='nba' AND player LIKE ? AND fetched_at >= '2026-12-28T20:00'
                           ORDER BY fetched_at DESC LIMIT 4""", ("%" + name + "%",))
            P("INJ", name, json.dumps([dict(r) for r in rows]))
        P("INJLEAGUES", [dict(r) for r in db.q("SELECT league, MAX(fetched_at) m, COUNT(*) n FROM injury_reports GROUP BY league")])
    except Exception:
        P("INJERR", traceback.format_exc()[-500:])
    try:
        rows = db.q("""SELECT label, ticker, side, price, contracts, status, kind FROM bet_results
                       WHERE status='open' OR (status IS NULL)""")
        P("OPEN", json.dumps([dict(r) for r in rows]))
    except Exception:
        P("OPENERR", traceback.format_exc()[-500:])
    try:
        rows = db.q("""SELECT ticker, label, side, price, market_date, created_at, reason, flagged, tier FROM picks
                       WHERE market_date='2026-12-29' AND (ticker LIKE '%SAS%' OR ticker LIKE '%MEM%' OR ticker LIKE '%PHISAC%')
                       ORDER BY created_at DESC LIMIT 40""")
        P("PICKS", json.dumps([dict(r) for r in rows]))
    except Exception:
        P("PICKERR", traceback.format_exc()[-500:])
    try:
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        P("HTML " + open(p).read())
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
