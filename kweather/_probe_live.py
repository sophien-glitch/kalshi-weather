"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA9LXW1T/OQ2i+g922bs+D
9WOaRDm0sPZQudLYQpQ4bXALWBcADFckp1j39EXeCej3tEB/s9Ybex1VNm4qMNQM
Zoc4oB4bX9u2Bl60Y7AP5SmxZvsJGeUoA4iVIhzupURSu8/W1Ar07fqQo6VczDj/
ikaDI2tZ7Ux3Q83bKLcON1WhlGE8oyi4Hdjp4KEDCrVvKqWdcw9ejnGiZDFdFxaU
ksAgnDeatCKzheiWdZpsBXBLaLWLWUbwMVh824N7Hvtoz9t8Y8wzQLCuc8DP+4iY
/jMAMyaLYkXZNHvPHmuYBDT8bMWfM8VP5VUA6apJZcBf45zEJNk0AITwyK5HhWh4
ePzdqpgY4jZJ6QkuNDr4F8P3liNkNlLA6mpVjuOW598OzVyyoKAwpZta8Krs0saJ
MF2CWUT1qgdxaD/le48x42FY4usuDTCVFvpGuNY7qC7WBK3TWpO50d3Vo18fdO2N
7yMAWHrIA1TbDRZaCWanvYqVudREGCHY+CUFGF74qnX5AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback, unicodedata
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        P("READS", [r["f"] for r in db.q("SELECT DISTINCT fetched_at f FROM props_lines WHERE league='NBA' AND fetched_at >= '2026-12-26T14' ORDER BY f")])
        held = {(r["ticker"], r["side"]) for r in db.q("SELECT ticker, side FROM bet_results WHERE status='open'")}
        P("OPEN", [((r["label"] or "")[:40], r["side"]) for r in db.q("SELECT label, side FROM bet_results WHERE status='open'")])
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = unicodedata.normalize("NFKC", page_check.page_text(h))
        P("TOP", txt[:220])
        j = txt.find("Today Sat Dec 26")
        seg = txt[j:j + 80000] if j >= 0 else ""
        for m in re.finditer(r"([A-Z][^·]{3,70}?) (?:New )?(🏀 NBA|🏈 NFL) · ([\d:]+ [AP]M)(.{0,500}?)(Buy (?:Yes|No) \d+ shares? pay up to \d+¢|You bet this[^.]{0,80})", seg):
            P("CARD", m.group(1)[-60:], "|", m.group(3), "|", m.group(5))
        P("PRETEND", "pretend" in txt.lower())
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
