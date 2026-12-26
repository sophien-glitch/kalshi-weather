"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA5GPo38P2ZVc6X+LMS7rJ
v7xnWAKkx8uh5tBpdkro9mAaD78BShuvlbF5QGaucM5EekJPhR+EcTzZy7k2pack
FwfEWPwBDDvbthH7FY9uMJqL9E6S5yuPfl4RNBSVh87xTXIiYJLxp6qa06j6Rugc
eD81rMbCQExwi/eqPEKARmQ77T0cQiJ8VsLFxpyegaI2URjAasubuycovtbSAMOB
1Y87yi6AsWmU1NYVtVn+x4kOipuiEHateHFFooM7OPVgi9jRpcZXA2j4MdulCOwa
NkGP0BHEjyEGDMvLu6KWXbv8ip6IIATie0vOT1Eu78tUWutyYpIYZF0wr8sNuJdK
uVxO9ZeWh0xgt1qOLDc9p7eFTgBvOzwIbWPWX7Zq/oVmxli3e6ai3ZNKEYGwOH1e
tswU8Kzvqd5vkGnZIU864QsM8pxzuBkvdVyd6p2BibCRz6AwyPc4j8QX/uDMFtly
IVTIQ/0dpMgfgLVhZOTDKK5rBx18pnGn88LAf0cGB6+HAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    try:
        rs = db.q("SELECT ticker, side, status, contracts, price, ROUND(pnl,2) p, day FROM bet_results WHERE day >= '2026-12-25' AND status != 'open' ORDER BY day, ticker")
        op = db.q("SELECT ticker, side, contracts, price FROM bet_results WHERE status='open'")
        return "\n".join(str(tuple(r)) for r in rs) + "\nOPEN\n" + "\n".join(str(tuple(r)) for r in op)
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
