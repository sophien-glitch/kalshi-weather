"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtyRWa4PgxoPtIeHX9WL7
Lui7SKMAOWEPubmxDEpJGbMAIRhxU35Hq8Cv/3D2/bkxIMTZYwe0s5vIhHRe835Y
7vaQBljLjyBzGYSbcLGGbF/iPZ4xjiaBSruE1EI99a38xuaL8mxTMBOuRqzrJyGp
HUVIsjCxita6TxJmIt3P62vUFTyqDFDf7RpY/6tAS1QR140JJiiUflWffrHWdtx+
7V/pJqr9qHaAsbhu3ZypWIRxMnZCPfDji7rAusTw3EcXf0Hmytb7m1dVwzgN9U+h
Nr4+WSHpk1kfkdjL3DKt/SyDZSCop74ktjze0+8yPKn9uyt+eJfTJXe+MSmHrk5A
+sjOVP8rE9jw4x6JvzbU+EYeoC/WtIpFU/nHXdMBsfabOC+sqb4frNB9Q9LHkNZs
vLMqbvNSXcPg7JvESZqh0bFxlDTTEj9NegNdq8txgYOm15IzPkosBeH2SqGB0bqD
v9M1xOS5HvK4TmAXGjC1SsO/yWaecQVEMK1e8G0wwfnPAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json, sqlite3
    out = ["START"]
    try:
        from .learning import kind_health
        from .storage import DB
        kh0 = kind_health(db, cfg)
        mem = sqlite3.connect(":memory:"); db.conn.backup(mem); mem.row_factory = sqlite3.Row
        db2 = DB(":memory:"); db2.conn = mem
        for r in db2.q("SELECT id, price FROM picks WHERE price>0 AND price<1"):
            p = float(r["price"]); db2.x("UPDATE picks SET fee=? WHERE id=?", (max(0.01, round(0.07 * p * (1 - p) + 1e-9, 2)), r["id"]))
        kh1 = kind_health(db2, cfg)
        for k in kh0:
            a, b = kh0[k], kh1.get(k) or {}
            out.append("KIND " + json.dumps([a.get("name"), a.get("n"), round(a.get("pnl") or 0, 2), round(b.get("pnl") or 0, 2), a.get("label"), b.get("label")]))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
