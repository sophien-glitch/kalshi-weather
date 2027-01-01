"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArdBgahlkpohpDaRIWhQs
3TYDaz93wSwct1eq8/+m6l0hbQbKuNFwjx5m3AIOS+pEV5CWFQKW4Z5dK78avr1k
VX6q0nhTtgcVUaIEmj0zH69MuJ8vw21EiIoJ73tsiHKCw+fWGZBbVW8U6jVZTYb/
HFjok4LYuB43U1k8Mu6xSAKO4U/xkjd2u1mlYCwIFC/mP0/sA/MQn959P3O9CgqL
AUoemOdRFzZavyWRN6C3bvE7oT4yREYxCDzD97nFKUDU41Ci7svBl1d0RjpXMqui
wUE5o//kvzjeuPtR6rykRhbySlqsNBF9b63CjFtZh39Nf16zqF0BTt5WDElRcMQ1
vmQgmjDmnRwJ7Jk7MxC9jqec2E/lhnAS3fgK1YRhvrbhQqVpk0OnFtnYU4Hq1MQp
FvEWRJUQwy9c+g6enP3RDoPfKIiWpLASJ/UwS8g2nkg4mO2ItXMyLDbV5jlN4GLl
AxHwPBEQZLpHdECNHOp8rP5D/cWATnPU0JRMeEa/3nVzAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        rows = db.q("SELECT ticker, side, label, note, kind, app_price, bought_at FROM bet_results WHERE followed_pick=1 AND bought_at >= '2026-12-30' LIMIT 6")
        for r in rows:
            P("BET", dict(r))
            t = r["ticker"]
            P("  PICK_EXACT", [dict(x) for x in db.q("SELECT ticker, side, tier, rule_set, market_date FROM picks WHERE ticker=?", (t,))])
            base = t.replace("PROT", "")
            P("  PICK_LIKE", [ (x["ticker"], x["side"], x["tier"]) for x in db.q("SELECT ticker, side, tier FROM picks WHERE ticker LIKE ? LIMIT 4", ("%" + t.split("-")[-1] + "%",))])
            P("  EVAL", [ (x["run_id"], x["ticker"], x["side"], x["flagged"]) for x in db.q("SELECT run_id, ticker, side, flagged FROM evaluations WHERE ticker=? AND flagged>0 ORDER BY run_id DESC LIMIT 3", (t,))])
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
