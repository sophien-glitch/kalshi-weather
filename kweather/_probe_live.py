"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvqVrqJIahfM776PQOpT5
GXNHBvscls0JukTdIqG2qd91nk20QzUvEOeH6+mpkPVgVXzeWKDhY1bGylPy4I7/
6i5KKU5jHS1Ctq+gjQVLPDe0ufsT5isWzmz67AtJdcAQO9VbYRHR/I1Zv6T+h12m
/n4AB6ytB7TBNNk7DhGgUirQIJEJlHRjIn9u+PHiXKSQefL/Ebz0UAJOi8+R9P28
u92z67/XVMhOTCj9gVKzovyedC/Tp09J4nLXAlErFyIWoVnNn4RFGkE2Y0ZuKSBY
nzKCc8CmgIT1P81CVhKKWNY2eBBtdHcYxWKjAPfKlIzAwDVww30qAEsp4KAl2HH7
vB+hl4Majzq+z1GrBEOHVBuy6SjQdViKDrV/W1smZ/ZEsN0CHMREM6qKtwr/yA2a
5x4NOIe+lb5szpoWThshSzW7R5kyck8TXyNHgTpvW8RN492ShIiCF7Jk/vKULLkS
Tc5vPBRoa+4J8nztwDcDSSb7zSN4E0BYU6q9ESAUAU+BAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json
    from collections import Counter
    from datetime import datetime, timedelta
    from .started_keep import start_of, STARTED
    out = []
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    runs = db.q("SELECT id, started_at FROM runs WHERE kind='update' AND started_at >= '2026-12-19T21:00' ORDER BY id")
    c = Counter(); ex = []
    for rr in runs:
        now = datetime.fromisoformat(rr["started_at"].replace("Z", "+00:00"))
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        evs = db.q("""SELECT e.ticker, e.side, e.category, e.flagged, e.skip_reason, e.ev_cents, e.price, p.ticker AS pt
                      FROM evaluations e LEFT JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                      WHERE e.run_id=? AND e.category IN ('sports','props')""", (rr["id"],))
        for e in evs:
            st = start_of(e["ticker"], starts)
            if not st or not (st - timedelta(minutes=10) <= now < st + timedelta(minutes=30)):
                continue
            k = (e["category"], "flag%s" % e["flagged"], (e["skip_reason"] or "")[:30],
                 "ev_null" if e["ev_cents"] is None else "ev_ok", "price%s" % ("0" if not e["price"] else "+"),
                 "in_picks" if e["pt"] else "not_pick")
            c[k] += 1
            if e["pt"] and len(ex) < 8:
                ex.append((rr["started_at"][11:16], e["ticker"][:40], e["side"], e["flagged"], e["skip_reason"], e["ev_cents"], e["price"]))
    for k, n in c.most_common(30):
        out.append("%5d %s" % (n, " | ".join(k)))
    out.append("EX " + json.dumps(ex))
    out.append("runs " + str(len(runs)))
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
