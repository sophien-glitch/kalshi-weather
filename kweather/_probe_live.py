"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwtuDCleU4myQPH1CDaj+
sTzqm0nDYVziXDjFne+xQWxZEgzATd4MIpcZGEpFxafgoqe8v0ztfaxeoHGMygyD
2AQleWBhUv/VURPnXlXykSEuzqR90sTDGUvQX2iiU0UsePFml6z5CxLrgtn5+bMY
VD50lBhYymK294tXUqwD7H0UUDRW7hXlDO6LZJnYgFtMYDctKea6OC2yUIcjPoSL
OKBsV0Tvqc7+neoRUzhROMdtjYcIbJMAt/Ufic/2u6jmHh9kW3JKqg9sQpJSSF/t
IV+rFlD/oITWDLFb++63CU5WxeOn5VfdZdZPRFtC3sDPJXXPuJ+BKE9H+HY3Q0zS
aiQ0rirMAdpUD39GBSA5pcrAkKHq1mgmJeWSmJqMdKnugEzqpNMfYABWkDfQYJPR
Mi0p/3p7/2l68BS2RSJtItnCiR5rz/n17wB4JiXWBSwZ0mxidnyUqM7aJZgssfhE
lGS+p33/U8x/ASEonrWZXUn9BUrL6UqLfpbt3F1+vEGXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, html as _h
    from . import digest, page_check
    out = []
    rid = db.q("SELECT MAX(id) m FROM runs")[0]["m"]
    out.append("RUN %s %s" % (rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"]))
    digest.write_digest(db, cfg, "/tmp/pgx_early.html")
    h = open("/tmp/pgx_early.html").read()
    m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", h, re.S)
    out.append("MORELINE " + (_h.unescape(m.group(1)) if m else "none"))
    for pane in ("now", "have"):
        for chunk in h.split("data-pane='picks:%s'" % pane)[1:2]:
            part = chunk.split("data-pane='picks:", 1)[0]
            for card in part.split("<details class='pick prow")[1:]:
                out.append(pane.upper() + " " + page_check.page_text("<details class='pick prow" + card.split("</details>")[0])[:520])
    for r in db.q("SELECT market_date, COUNT(*) n FROM evaluations WHERE run_id=? AND flagged>0 GROUP BY market_date", (rid,)):
        out.append("FLAGGED %s %s" % (r["market_date"], r["n"]))
    for r in db.q("SELECT odds_at, COUNT(*) n FROM evaluations WHERE run_id=? AND category='props' AND ticker LIKE 'KXNBA%' GROUP BY odds_at ORDER BY n DESC LIMIT 4", (rid,)):
        out.append("ODDS %s %s" % (r["odds_at"], r["n"]))
    for r in db.q("SELECT DISTINCT substr(event_ticker, instr(event_ticker,'-')+1) g, MIN(label) l FROM evaluations WHERE run_id=? AND ticker LIKE 'KXNBAPTS-%' AND market_date='2027-01-02' GROUP BY g", (rid,)):
        out.append("GAME %s | %s" % (r["g"], (r["l"] or "")[:90]))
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
