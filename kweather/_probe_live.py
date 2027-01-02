"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA8hc4BXy7VD0rC7F7YTHP
ocQZcZ06GSjtg2K5bGIFB0nV9SkQsDhKIBfCR9qnLw1TIYYpg93XTjzOJBItZvBS
HETO49MA3KMbrGTYRClN1wv6R9f5uSRKgQ5gO/uMf2hs0+1tSRarrn4BNsQsgzO7
5HERl3HSo7XSeFXDnANFOJnCKep0JjDHi5tiIs2WXhlcb4LazI0JIq7n07hXMC88
saStsdKRF02kK0XZvKOMkBoiIK013W4s1HyW1hwbq36pPuVBJrwX0hkLPk8AC43c
+J3NE8oP0I0XFit8ehJO/VO0HP03BMm8z3Nzo4UsOpi588141QSoGYIslnNoBS1n
619jS5mveSK2HGSWfvkW9kpG/fgJhVyV3Jw53eM95Dwj89gW8DnggGiWY2kKZ9OA
mr0BH5T2fhN/AnbhUnuOPlltaBIP1OnBoCdZbBRd2UV8N6VU3LpE0o7p+ddcF2j9
RaWGtRvZSjw3U+2u5AuaCRtaGnukMk8TE6eh8mPGtulhAgMBAAE=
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
    for pane in ("now",):
        for chunk in h.split("<div class='sortable notbet' data-pane='picks:now'>")[1:]:
            part = chunk.split("<div class='sortable bet'", 1)[0]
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
