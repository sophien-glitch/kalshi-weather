"""TEMP probe (deleted after): the live page's text, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, os, re, zlib, html as H

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsDCleEH9tj40xUh0x9cJ
xW2026+ARQcsbcnnHN/ODF5xFll8w6HhnaaX4lgPivy2xW1L/ryaE8gJoNsnJ2RV
F0oGbRRmnxq0XEYY1Dz3UJ8Z3Pqi0XtvbDEd5RoxLpXnBMe8DzFx4lcV9W60NvZf
6/OWrRxZAuvaaNFX6kEroQklH7qjZZT/2R50UIusqCjf69khv2TqVq+cFhs0kNub
y902cRPIqo6wVfqlqJUetkck3+aBZCbaaA1MXQJklXT/QYDSGmumKdkILEkYtot7
NTzezZ3TdgUiLtvWafm9GFX7KsNW7Za1qupn35lLEUiAOYKZ5Lw3FNoholf275Ik
BGFfylzX/iHeghVcbg0U3ylFZ3eXHsvJB2jphF3CBQrYWcCS0j4+6bmEyVNLw1zs
Jzl5Tf5aOAmKVbyHHsg28+57CPywPLpAv0CfDPbj1CXqTh0KESoZKxOk5sb2RYCH
AIHboNiTWbAH1mfBoBMjdvkO23eYLalPNgoTVFfRtnGLAgMBAAE=
-----END PUBLIC KEY-----"""


def run(db, cfg):
    from .digest import write_digest
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            write_digest(db, cfg, "/tmp/probe_page/index.html")
            s = open("/tmp/probe_page/index.html").read()
        except Exception as e:
            s = "ERR " + repr(e)
    t = re.sub(r"<script.*?</script>", " ", s, flags=re.S)
    t = re.sub(r"<(?:div|p|tr|h2|h3|section|details|summary|span class='prsub|span class='rwhy|span class='khead)[^>]*>", "\n", t)
    t = H.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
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
