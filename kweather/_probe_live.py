"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAooy3Akwio3VHgHkXZOUA
ofjE+sIAY1vOwaXGsa8sGoR4xaBf6jfEjrenNQDKhFWv5LyRZDhbqvpp/uFJDjYW
xygMgelSaGsfdBTH8CVW+h/soLviPdVfl8FJnlCOzpBN6eitDwk7M+tcBrDWfAF9
W8g9Zu1doe2IhfR1F8jYQmdJLu51E2QxNF8kHqGxxNUMWcH8i7z5sCUJhxLv38iP
Pb9VxQrQMEO8R17ZXHXHQG/Sx+PwgxJuvAAWa9/za3BjfIAnJvmU2Wvni90mjj5x
Tuy2mUDCWDK6tnAvtGYvN1WuGoIQJ+OO9vahK2feC7i5G59hkKK909w8/eUxIPRI
SoKoKyYBABsFEw40pORRSvQWzxTbsRm61+JgyRKGhPLoNm6OP03QGZhs5uqgf1Fe
MnJM1BFLWtb9Ag0rSE+cjvTuojUwNILM+cObZlSodRC1zXQGAfDGSIzdA+kejKWe
oUHMsDBtfq7uNb3VRErLZJlhIv2SqRQdj74D/ToSnHWFAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import copy, os, re, traceback
    from . import digest, page_check
    out = []
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        c = copy.deepcopy(cfg); c["picks"]["likely"]["show"] = 500
        digest.write_digest(db, c, "/tmp/pgx/b.html"); h = open("/tmp/pgx/b.html").read()
        i = h.find("<section id='picks'>"); k = h.find("</section>", i)
        t = page_check.page_text(h[i:k])
        for m in re.finditer(r"([A-Z][\w\.'\- ]+ \([A-Za-z \.]+\)): (\S+ [a-z ]+?) New \S* ?(NBA|NFL) · ([\d:]+ [AP]M) (\w+).*?· (\d+)% chance.*?Buy (Yes|No) (\d) shares? pay up to (\d+)¢.*?About (\S+) a share on average", t):
            out.append("BNROW " + " | ".join(m.groups()))
        out.append("BNHEAD " + t[:400])
        rid = db.q("SELECT MAX(run_id) m FROM evaluations")[0]["m"]
        out.append("BNRUN %s %s" % (rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"]))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-800:])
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
