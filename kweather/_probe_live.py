"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxzlh5iaCCqfOPa3T03Cj
Atb7sh3Np0MtEHdliz0DVrV07wqrGNidiwBfLqUMiCOOKBJ8Gj0OCJjhekQRnAoc
s+yw1tKLGcihLt/glCxSHYGDcoKyJTCBt7PCjtDLD7kaVgaLDHXFggL3Xy944I97
r3CtMXtBQGNX/rvLodSn9LOmB9lhUER8z0tG2m5cwf7XHXhSKbEvZild9HtRmLtv
Nd4c+2X6PPR/8h4e/Iu8GNKNfmflAkCN0SeXEjdduMbtd7VvI7bkYlGZOpqDzAI7
JiLUGsPfvnNd5R38Ago96JKyZt4QGmZ9NKbuDUt162sqEH0W8OKtT7S+7qzxsbKe
V5OYA8Gf4ARPXfGqlWCVM21RyEAiSCFmc2OPxbELUxdDeb/bHtFUnDqd3ThRO46f
NtaOSRpq6ZxHE3sizJOKaArvPzWqVXPFWYyIZW8V1LO+iIWgE71mwhkXvLmmfS2A
taVzWqhTHsxECYU6YMpHDQCdethCSriha2nHNHyOSYfLAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, tempfile, re, html, copy, time
    from .digest import write_digest
    from .page_check import more_line_problems, betnow_cards

    def render(show):
        c = copy.deepcopy(cfg); c["picks"].setdefault("likely", {})["show"] = show
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, c, p); return open(p).read()

    def cards(s):
        out = {}; parts = []
        for mm in re.finditer(r"<div class='sortable notbet' data-pane='picks:now'>", s):
            seg = s[mm.start():s.find("<div class='sortable bet'", mm.start())]
            parts += seg.split("<details class='pick prow")[1:]
        for c in parts:
            a = dict(re.findall(r"data-([a-z]+)='([^']*)'", c[:c.find("<summary")]))
            t = re.sub(r"<[^>]+>", " | ", c); t = html.unescape(re.sub(r"(\s*\|\s*)+", " | ", t))
            out[a.get("key")] = (a, t)
        return out
    s8 = render(int((cfg["picks"].get("likely") or {}).get("show", 8))); sall = render(9999)
    shown, every = cards(s8), cards(sall)
    m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", s8, re.S)
    out = ["START", "STAMP " + str(re.findall(r"data-stamp='([^']+)'", s8)[:1]), f"SHOWN {len(shown)} ALL {len(every)}",
           "MORELINE " + (html.unescape(m.group(1)) if m else "none") + f" CARDS {betnow_cards(s8)} PROBS {more_line_problems(s8)}"]
    now = time.time() * 1000
    for k, (a, t) in every.items():
        if k in shown: continue
        st = a.get("start") or ""
        out.append(f"HID started={bool(st) and float(st) <= now} start={st} {k} prob={a.get('prob')} price={a.get('price')} "
                   f"maxp={a.get('maxp')} oddsread={a.get('oddsread')} | {t[:1500]}")
    for k, (a, t) in shown.items():
        out.append(f"SHOWNCARD {k} | {t[:160]}")
    from .page_check import page_text
    w = page_text(s8)
    for pat in (r"How many[^.]*\.[^.]*\.", r"Small picks don't show[^.]*\.", r"Bet now's line under the day[^.]*\.[^.]*\.",
                r"Sportsbook alternate line beat the close[^N]*"):
        mm = re.search(pat, w)
        out.append("TEXT " + (mm.group(0) if mm else "none:" + pat))
    i = s8.find("Bet now's line under the day")
    out.append("REFLECTHTML " + s8[max(0, i - 700):i + 300])
    i = s8.find("<b>How many</b>")
    out.append("HOWHTML " + s8[max(0, i - 300):i + 900])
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
