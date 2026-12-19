"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA0djof+bZ6aHQBMRk54Ez
zB9P4FGatqvqN+I6b3RvaUojGv2LOjAU3Kp3iVE+lM31NAKenSsmjkmzzQhWwuxu
OzhMZr7c9OtDSCzYIMZE1U1i7FLwgThij2czVEvR5FStR05mKFCFWTiSZDBgHcUl
PRt5ZFUhP9wBQqq+VN6VeQrF0VJ7UwLoZqVqziUx8qdnC46z/LxCINwmKbb/KHdJ
oSph/TIANfF1dooo4OzXxGYmhQihQPZm6wQZscXreqjdV8VQfG3gc4UiwFZ7s+SI
AbgJBx3oBG2AqHY2ZHkLY8mLX+jbsPzwrVrbO9QibNmNcl2saW14GsEhAnDdTgde
3unM9AtpMZ7yPE2iKAfpDH8DeUIxASUc29g+Tm9Y5Hod5kYYfDVeDcSKHbyi38dT
lVuUAFqVMoN61cBZkx8Bj48GKDch/8UaBDZgnDFO8XtACwSEd3FIoCA/vkP6ogfs
rV/0FDml7CFHU2J+YuzHru5CCKs9RRuHZur2xQ7jGuCPAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import re, html as H
    from datetime import datetime
    from . import digest
    from .sports import EASTERN
    out = []
    g = digest.gather(db, cfg)
    today = datetime.now(EASTERN).date()
    page = digest.render_picks(g, cfg, today)
    def txt(s):
        return H.unescape(re.sub(r"<[^>]+>", " ", s)).split()
    # segmented control and notes
    for m in re.finditer(r"<(?:button|a|span)[^>]*class='[^']*seg[^']*'[^>]*>(.*?)</(?:button|a|span)>", page):
        out.append("SEG " + " ".join(txt(m.group(1))))
    m = re.search(r"data-pane='picks:skip'", page)
    out.append("HAS_SKIP %s" % bool(m))
    # each pane: day headers and rows
    for pane in ("now", "skip"):
        i = page.find("data-pane='picks:%s'" % pane)
        if i < 0:
            continue
        j = page.find("data-pane='picks:", i + 10)
        seg = page[i: j if j > 0 else len(page)]
        out.append("== PANE " + pane)
        for mm in re.finditer(r"<summary class='prs'>(.*?)</summary>", seg, re.S):
            s = mm.group(1)
            t = re.search(r"<span class='prt'>(.*?)<span class='newb'", s, re.S)
            k = re.search(r"<span class='prk'>(.*?)</span><span class='prl3'>", s, re.S)
            e = re.search(r"<span class='edge le'>(.*?)</span>", s, re.S)
            sd = re.search(r"<span class='side (\w+) sidealt'>.*?<span class='lc'>(.*?)</span>", s, re.S)
            out.append("ROW|%s|%s|%s|%s" % (" ".join(txt(t.group(1))) if t else "", " ".join(txt(k.group(1))) if k else "",
                                             " ".join(txt(e.group(1))) if e else "", (sd.group(1) + " " + sd.group(2)) if sd else ""))
        for mm in re.finditer(r"<(h3|div) class='(dayh|day[^']*|gh|ghead)'[^>]*>(.*?)</\1>", seg, re.S):
            out.append("HEAD " + " ".join(txt(mm.group(3)))[:120])
    out.append("SNIP " + page[:1500].replace("\n", " "))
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
