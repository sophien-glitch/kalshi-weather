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
    import json
    from collections import defaultdict
    out = []
    rows = db.q("SELECT * FROM bet_results")
    keys = rows[0].keys() if rows else []
    out.append("COLS " + ",".join(keys))
    st = defaultdict(lambda: [0, 0.0])
    for r in rows:
        k = (str(r["day"] or "")[:10], r["status"], "app" if r["followed_pick"] else "own")
        if k[0] >= "2026-12-15" or r["status"] not in ("won", "lost", "sold"):
            st[k][0] += 1; st[k][1] += r["pnl"] or 0
    for k, x in sorted(st.items()):
        out.append("DAY %s n=%d pnl=%+.2f" % (k, x[0], x[1]))
    fin = [r for r in rows if r["status"] in ("won", "lost", "sold")]
    out.append("ALL n=%d pnl=%+.2f" % (len(fin), sum(r["pnl"] or 0 for r in fin)))
    out.append("NOTDAY n=%d" % len([r for r in fin if not r["day"]]))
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
