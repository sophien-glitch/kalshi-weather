"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsgQs2OGxaAZhDO6Hddwy
JvHRtSolsOEonR2gs047kaFb64MgBc6g65Gk7KYvvAeaHvPgo5DLuEqrIbFQzp/x
5hm3FXEnAj8U7dgubP6bPs7lftljts8yfGOClj6HZznT32RuT4Utz2YRKMcgHzWu
S5U05DsittHUzq35luQ35DmBW9MCBQ4JNNNopUuFuh8bW0Zwg67FPPzAHN4hsFRo
E7O66nN5X9Hu+kowm782TRKtE7NkGXR8AEIDZ1GgdFgIDPGURyHuC4W8SgSBD8TK
TNtYSA+wTtGOwlIsqXIdPl+6tHx6xpMb1t4SMI8U1oCbHX4xJm0Ib4kUmuNpjgU4
vItKX7thDOoJbY5H7MGOloBNAVBfHZmeFvjUzdWnHL51+qKnXGbBf54V2YOZTWe+
p4cDE1nUw9Blceo1LwmJwnOajpiXn3Js2TS242scad+HQY/0XoGV0kktv+sNDncu
r714MJueRg6TqNsxGwVZv1dSs+iEFAt4AR90kFJyWCoBAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html
    from .digest import write_digest
    from .look_check import _sections
    from .page_check import page_text, more_line_problems, betnow_cards
    p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p); s = open(p).read()
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s)[:1])]
    m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", s, re.S)
    out.append("MORELINE " + (html.unescape(m.group(1)) if m else "none") + f" CARDS {betnow_cards(s)} PROBS {more_line_problems(s)}")
    for tab, chunk in _sections(s):
        t = page_text(chunk)
        for mm in re.finditer(r"(?<![\d.,:/#\w-])(\d{4,})(?![\d:.,]\d|\w)", t):
            if 2020 <= int(mm.group(1)) <= 2030: continue
            out.append(f"NOCOMMA {tab}: ...{t[max(0, mm.start() - 160):mm.end() + 80]}...")
            i = chunk.find(mm.group(1))
            out.append("HTML " + chunk[max(0, i - 400):i + 120])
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
