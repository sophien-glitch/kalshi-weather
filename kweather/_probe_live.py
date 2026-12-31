"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAm1lgX5e8BhQCrkbpCy03
aDlXuVptEqL9QVL/Fa/z5MHNn7uK8v4wPgw+IaP3VnKYmZmyx/VnMTiEHhg9uLbc
m9QK8BssR6bglc7wv30rtVXdxNjqZCpFpQAh4ZS99DC+FlXtMWaw39ojBh3QDbXR
Zk31Zw+eyGEbCxrOzp6RVmF6YZ7GOOjV4tp0c6owHWmvsHlj5FJLhLMxIDe8ZJX1
ouKtFKrRA5WNHHsHTWyVYCcTdFozt6Wl5NdGcjYGAChsfMuHbqgu8irRJN+4Oc0K
GTz/4guaI/SFFXirBQHWzBYr08EHYTvtxVqWR9dxbtgfcnOkW3Xj0HpirbzM3JGk
K2CEfr2Dfo8NyaM+71RtfaX/68ypkrlWQtYhQ7c4UDCeieADCMft6N98XmwKa6bf
KJAYPVQOnM/tIHJ2H8e5RMcOb8fJycryh3eQNUlJxXnpNE5pyr6M5VPSBx1Xo4vt
ybllupLN+MuOClnGWEFbMFKStqgoT2/k0ODPOcskBWY1AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html
    from .digest import write_digest
    p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p); s = open(p).read()
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s)[:1])]
    i = s.find("<section id='picks'>"); j = s.find("<div class='sortable notbet' data-pane='picks:now'>", i)
    head = re.sub(r"<[^>]+>", " | ", s[i:j]); out.append("HEAD " + html.unescape(re.sub(r"(\s*\|\s*)+", " | ", head))[:1500])
    seg = s[j:s.find("data-pane='picks:", j + 60)]
    for c in re.finditer(r"<details class='pick prow.*?</summary>", seg, re.S):
        t = re.sub(r"<[^>]+>", " | ", c.group(0)); out.append("CARD " + html.unescape(re.sub(r"(\s*\|\s*)+", " | ", t))[:400])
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
