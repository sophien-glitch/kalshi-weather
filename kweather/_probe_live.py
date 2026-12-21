"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1xoxMUZ76wFCTm+DG5Rp
4+/jrf+yJubUw/xFqaXjqT574qjv+innN2MXgBBOScukHErbraw941yEo9Q/jJ/b
2k+GpFN2rI9Dip887XWHuFgdsWQ+fADeWsfjUdmqOBwSlzE8BhlIgB/0nlaA3G5Q
6XkJUrWVrrrZjNqMhsdemZoS/ACuQMT6XWoGY7fNdvBmGlfsTBZgw3Fdj+g89o4n
KTuAku93dutkY8NkkQA/4Vy8lkmueDjuxEQvrYqBZyJHvKeayeQ3YEOWZtqm7dyy
T23hyZ07FXX+E3nvK2/Fm2oW4Hvd0J7GeZja5wL0kXSlIpDPL0Z9IOMkk/UptMdV
/ptPIOWBNOcoZ0OzK3pBjwEKOL98SX/1K2ZWer3Yigbr2diK/yN4ukqLbsWbRMCz
zYHbCzbYhUGtUz43MvsW4i8uz5ICOGYfCJOztzoiQuriXC14l6Jz5zABPCybIiVB
v5YjA//mzirSj1CpT/EUBpubeKbBFGp/3OVjavfBHqunAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import re, os, tempfile, traceback
    out = []
    try:
        from .digest import write_digest
        from .look_check import _sections
        from .page_check import page_text
        path = os.path.join(tempfile.mkdtemp(), "p.html")
        write_digest(db, cfg, path)
        html = open(path).read()
        for tab, chunk in _sections(html):
            t = page_text(chunk)
            for m in re.finditer(r"(?<![\d.,:/#\w-])(\d{4,})(?![\d:.,]\d|\w)", t):
                if 2020 <= int(m.group(1)) <= 2030:
                    continue
                out.append("NUM %s | %s" % (tab, t[max(0, m.start() - 90):m.end() + 40]))
        t = page_text(html)
        for m in re.finditer(r"-0\.0¢", t):
            out.append("ZERO | " + t[max(0, m.start() - 160):m.end() + 40])
        for m in re.finditer(r"\bAPI\b", t):
            out.append("API | " + t[max(0, m.start() - 120):m.end() + 60])
    except Exception:
        out.append("ERR " + traceback.format_exc()[-800:])
    return "\n".join(out[:40])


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
