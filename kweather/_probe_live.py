"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsC41pPh3Vake9emfotpc
hZTxiaFfqU1AL8iv2u8rfnILKfJzpTSTdqy8bRAoku2bGRKwjVulfTEXaRqx5uFR
/grgIMhdVB6p1wSRPyis5QRK1qiDsewM5nbMjtNlFvyuLOHq0MTcq3UazKeYBrLJ
L3+CtjDeCH0YOWu0y9korzhSmYAPEnowYo17qvin4dAgaZ+zcQ0sJnOu1Om6tshz
eNvYC5PACyaezpCAlAa9eOZbSf7i7TV9gaodS+E8tijgQu9puXCIIn+QH3XB5gjF
bnaOofK1NApb/8ng4WsLzNXeBAP0Ud/1m4yS5rmo0QA0ikSWe5USpVXiSWhbV2mM
LbkoQeIvQPs+QCbtrXhdIFZI2dFYCyYyV52xlIMKQ50ZQxQ9K0R6f8B3PGuib93a
Qvy36TI7nLNayFfqiagNiv8F+xLWXD2YaSUQMIjfHmxEVk+ehfErT9i2CtKDNYK2
K6h7PtQA95K1ZTfm0Aq5xrlrch6SYxisYaYa4Au8fpuvAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html, copy, math, time
    from .digest import write_digest

    def render(show):
        c = copy.deepcopy(cfg); c["picks"].setdefault("likely", {})["show"] = show
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, c, p); return open(p).read()

    def cards(s):
        j = s.find("<div class='sortable notbet' data-pane='picks:now'>")
        seg = s[j:s.find("data-pane='picks:", j + 60)]
        out = {}
        for m in re.finditer(r"<details class='pick prow[^>]*>.*?</details>", seg, re.S):
            c = m.group(0)
            a = dict(re.findall(r"data-([a-z]+)='([^']*)'", c[:c.find('>')]))
            t = re.sub(r"<[^>]+>", " | ", c); t = html.unescape(re.sub(r"(\s*\|\s*)+", " | ", t))
            out[a.get("key")] = (a, t)
        return out
    s8 = render(int((cfg["picks"].get("likely") or {}).get("show", 8))); sall = render(9999)
    shown, every = cards(s8), cards(sall)
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s8)[:1]),
           f"SHOWN {len(shown)} ALL {len(every)}"]
    now = time.time() * 1000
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
