"""TEMP probe (deleted after): the live Record tab's HTML, encrypted with a one-time public key."""
import base64, json, re

PUB = open(__file__.replace("_probe_rec.py", "_probe_rec.pub"), "rb").read()


class RO:
    def __init__(self, db):
        self.db = db
    def q(self, *a, **k):
        return self.db.q(*a, **k)
    def x(self, *a, **k):
        return None
    def commit(self):
        pass
    def __getattr__(self, n):
        return getattr(self.db, n)


def run(db, cfg):
    from . import digest as D
    from . import combo_log
    combo_log.record = lambda *a, **k: None
    res = {}
    try:
        D._write_digest(RO(db), cfg, "/tmp/probe_page/index.html", False, lambda s: None)
        html = open("/tmp/probe_page/index.html").read()
        i = html.find("<section id='record'>")
        j = html.find("</section>", i)
        # Record contains nested sections? take up to the footer instead
        k = html.find("<p class='foot'>", i)
        res["record"] = html[i:k]
        res["tabs"] = re.findall(r"data-tab='([^']+)'><svg[^>]*>.*?</svg><span>([^<]+)", html)
        res["len"] = len(html)
    except Exception as e:
        import traceback
        res["err"] = traceback.format_exc()[-3000:]
    data = json.dumps(res, default=str).encode()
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
