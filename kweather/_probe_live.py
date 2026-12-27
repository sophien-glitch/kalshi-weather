"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAhwhnDvaPfRecQ1a1RZ7t
5UFp3Fkv8FJZ5pEJEraNOppadmCBb0WlHnltv2ixIWTrEFJLfK8UMT4UcrkYrLF6
Ea5azGVrMbbBvNWL2X0IT3NWq0wRHnJe2P2tcBjTeaAonFLoMzEoKrqki+cFI82F
YAjedzc5KOUCtgv9iJ96wbhdWDOdt0a3idtQhHAKYAWmxoDC8L6ckSKQ5O8oBbjy
dHLDdBWfVAiDWxd7JmJdZM4DUiv4HcS9vIyPeocviic2W0pZsuv08mQuHNGmDSI4
AcgNgsrQvfmbgpUZ7k0/0HTAg8w0+uGiECqUJePWU7CYLiB2x1MB7yJcIQ5x/f8k
LDAX1l4ODKJ/EPR7L6N+CtTnkhiE9y+Pw36nIE7sPnSCfeBQAqmBsQxznUMAnUcI
WT9hcn1Qau3seA3eDBKPm2DMgJIhVWdkNPZmKX0H+SIrN+C/W6ktCP05cJL/RAEW
QlctaiNLJqX83vJBXHBblYsdM7bSWIoXrmUK2hEop0DZAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, re, html
    out = []
    try:
        from . import digest
        from .bet_scores import load
        digest._SCORES = load(db)
        for r in db.q("SELECT * FROM bet_results WHERE ticker LIKE 'KXNHLGAME-26DEC26%'"):
            out.append(f"NHL {r['label']} | {digest._bought_words(r)} | {digest._score_line(r)} | {r['status']} {r['pnl']}")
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
