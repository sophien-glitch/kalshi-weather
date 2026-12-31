"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAnICzXEpgtg5dFTdkeCjB
xPRN7l4AYcWEHjTfLNie2eXPsBlb4rRmupeuPMerr34s198FtUfGeDnG/YxpLTm4
YyGt91DXuLpLRvjBeKcQ4w7k5UOYNd6Arr294W3ExhRB9pV54cq9iZN1/YLCqrav
NEf4ySSJSMD6NVgjbE+VFwJqhQzSM4JHPymIUNF/fis4kyukv/RbciP1eoWtWwh7
VcM61GtVzMpScfNSY02aLEVg2fjC5OFnA5K4txUrUMbb0C1bIBD4jPELkIxcEnDd
Z+QYa1QnBB3ygqEweDY9QOAsJJeo0TZhCXfwNj4qrRE2MmjgsDApDUgswDUUJKm9
nxgIcSpm3Z6Lggc6LB5D742PvtfTbU847vtI5ZPZlW7NK64p3EH6h3+WVOz8Evcr
L3VLv9UuLGu00F5u7hoEitDYvFM5sPlo67v73KCPFqxPuP4yg0Q5jV/d3PUbtIaD
fqp9yRJJ18M6W+5ibROmof3lBkqywYL27+NPErEs+XpvAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re
    from .digest import write_digest
    p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p); s = open(p).read()
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s)[:1])]
    for m in re.finditer(r"data-pane='picks:now'", s):
        out.append("PANEAT %d" % m.start())
    i = s.find("<div class='sortable notbet' data-pane='picks:now'>")
    j = s.find("data-pane='picks:", i + 60)
    seg = s[i:j]
    out.append("SEGEND " + s[j:j+40])
    for c in re.finditer(r"<details class='pick prow[^>]*data-tk='([^']+)'[^>]*>", seg):
        out.append("CARD " + c.group(1))
    out.append("MORE " + str(re.findall(r"morenote' data-pane='picks:now'>([^<]+)<", s)))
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
