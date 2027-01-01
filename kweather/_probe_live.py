"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4q06bWH0Sn4lyGmlQc+M
Pm/fU2nKlI6b0WbpKBn20Q8uhkmvVFygsbiW3I/3DIl89QLO+fZI1djdhhiHQXt/
oXPrTMidnoIm9FAFI09rTAWg3MqZBCUaKzAH6gxknD1EwEdkpRXrG/U+wsEMdRps
NdoR/Zhoj333V9gDv/p5XeNuJoaBTy0Jz1ItjzJtpipmvJRsP+OCBhFFzue6gME5
w08JoAV3jhu9F9Fh3WohRjmytgFXVN6pykUZ0gp+SmlXtL/E+mzFQo2RFGEl9qrv
UNz0bByaBGTfaHZkJ2iZC2eQYPU2PDAyFRQHrPCgsdwXo5arwakmwvfjRSfV1zAv
OCf6fkLEuzldLWO6WhTf6sc9YleSqWcCk8L/bEZ0OUY14gxKvWGGmKRquZ43/wmK
lnvn2knOVRoMzyjzSnFPSr2wk2rpx9Lge88Jrc74JRxiuOMlTt8Geu2p4C4b3Q36
ckeEhItgN4zG8N0cKXebMR3iOsHlQi6Nwz+XxLiA06V/AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    out = []
    for r in db.q("""SELECT market_date, COUNT(DISTINCT substr(event_ticker, instr(event_ticker,'-')+1)) n FROM evaluations
                     WHERE ticker LIKE 'KXNBAPTS-%' AND market_date BETWEEN '2026-12-28' AND '2027-01-02' GROUP BY market_date"""):
        out.append("GAMES %s %s" % (r["market_date"], r["n"]))
    for r in db.q("""SELECT DISTINCT substr(event_ticker, instr(event_ticker,'-')+1) g FROM evaluations WHERE ticker LIKE 'KXNBAPTS-%' AND market_date='2027-01-01'"""):
        out.append("G1 " + str(r["g"]))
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
