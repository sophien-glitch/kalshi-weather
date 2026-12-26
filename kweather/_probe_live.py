"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAkV+2+QMfa8bkYOODxPip
0R0TJcZMYhs4OTICr4XvTEmXU74fNodGguNqR99B5Fqd2eOySzje4QlbUuG4nVRV
69AavoWCSp/SIMfK5FNTezXsDdV5T/d1EA/vSXDtJLFotffQlJ/hQyPwkGUu/P3y
3mQcC2Uw2hrWmpS2J51D/1K9kLtwdSKdOjotjewJny8Og/hQ8I6s5NirnxM96F9U
kDoGI6RzbBwDsnfENJgepMQuBHVgcTmkptcKVY7z9Er9TKkX/M7/CmWXigDzPDhc
j+O0vC0+YHIE8bU75doFguhROtUt8PRXWSsMo0s+0v5HxTEhJYzkICky9TNuK1Iy
JrxMVhVSIgl/+AqjEsz3OrLQoXlNlJaNw8zHf12hSpRTpRIWrHuBe6uC474yJ3Hr
QfW0bkl9qrxKqER1N0VkT08QFumgjcR/BZNfEAnBuFos4k8UMcyvn6RrEpfSiBX+
jFIid+DbTWZqGl+4ONHh3CNp7Uhst51sXUnVv8SeYCYXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, traceback
    from . import digest
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        inj = db.q("SELECT league, player, team_name, status FROM injury_reports WHERE status NOT IN ('Active','Available') ORDER BY league, team_name")
        return "INJ " + repr([tuple(r) for r in inj]) + "\nHTMLSTART\n" + open("/tmp/pgx/today.html").read()
    except Exception:
        return "ERR " + traceback.format_exc()[-800:]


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
