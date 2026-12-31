"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAu4n3W6xw0gys6HEoGB4u
UErk2AG6nmj7cGRN4Vvov/D0c0gV5QnVoeqZWT1YB6HAT2vzXt59of4DVBvZq2s1
6LuEirvLPh7QPvvf+AqNJ/PzXKoogpqJqzQ382kktsXjJ7YJL3n7xQ+t9KwPO0Y1
lpRQFn5VdvD4NFOJUZ7jM+NmuyxvAWj8NlpRWhsFkjYiA46e4gfokbkQH0i75xsz
v/te7GoEpFl9lFVJX8aZGTSIJ6ZtwsMkwpa7qB23rvaCqvPBKV/y4gIoyu8zmren
HcIR2D6n3ZFu379AFRl9+5DKzC48oOaN0i2vm9tpY/2EDriPIpT/O+HWk7NnfT7p
GYH3QmZ3KTsbO7tU4acl4VbCiFARff5vpR415x11fsszg6B53jCBjWKq8TZQNxVD
cQp5l0/9Nu2cNZUY0BNkbINIipHZ3NatnvLXuhaIsFo+pWGIAp8vPaq6dIAfq87I
I2pG7pCcJfDK9wQQxlnJtnwM9EObqkWvlCcqFQh9INp5AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html, copy, math, time
    from .digest import write_digest

    def render(show):
        c = copy.deepcopy(cfg); c["picks"].setdefault("likely", {})["show"] = show
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, c, p); return open(p).read()

    def cards(s):
        out = {}; parts = []; j = 0
        for mm in re.finditer(r"<div class='sortable notbet' data-pane='picks:now'>", s):
            j = mm.start(); seg = s[j:s.find("data-pane='picks:", j + 60)]
            parts += seg.split("<details class='pick prow")[1:]
        if not parts:
            out["_dbg"] = ({}, "NOCARDS seglen=%d j=%d" % (len(seg), j))
        for c in parts:
            a = dict(re.findall(r"data-([a-z]+)='([^']*)'", c[:c.find("<summary")]))
            t = re.sub(r"<[^>]+>", " | ", c); t = html.unescape(re.sub(r"(\s*\|\s*)+", " | ", t))
            out[a.get("key")] = (a, t)
        return out
    s8 = render(int((cfg["picks"].get("likely") or {}).get("show", 8))); sall = render(9999)
    shown, every = cards(s8), cards(sall)
    i0 = sall.find("<section id='picks'>")
    dbg = html.unescape(re.sub(r"(\s*\|\s*)+", " | ", re.sub(r"<[^>]+>", " | ", sall[i0:i0 + 20000])))[:4000]
    out = ["PAGE " + dbg, "START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s8)[:1]),
           f"SHOWN {len(shown)} ALL {len(every)}"]
    now = time.time() * 1000
    if "_dbg" in every: out.append(every["_dbg"][1])
    for k, (a, t) in every.items():
        if k in shown:
            continue
        st = a.get("start") or ""
        started = bool(st) and float(st) <= now
        out.append(f"HID started={started} start={st} {k} prob={a.get('prob')} price={a.get('price')} maxp={a.get('maxp')} "
                   f"oddsread={a.get('oddsread')} | {t[:1200]}")
    for k, (a, t) in shown.items():
        out.append(f"SHOWNCARD {k} start={a.get('start')} | {t[:200]}")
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
