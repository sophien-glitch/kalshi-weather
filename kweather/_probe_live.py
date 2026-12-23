"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtL+gxq4oRWUlUlA5yPjl
ZSXmueYKSB21p0wx3vUwlAHhso0CqfijobEk7sXpwa31cS8bA96c9t/X/nBDOZiy
rwcGYmS8rhjCwEBvqn2atWVwayCGwhR5vxjuFQp2+n4cQLlc4ESpwOQilmmF4Tno
hJ+MZWaHy94KXa6/ww/7qmlxKJXIq0yrj09fQW10dG6h79tRddPOduI+Ngf9Rp4b
buj6u9Qt48bS54efTW2lTY4pdJbAWSwz2vTzCvC/P6fAbBinlJ+6+CjN6qc1oDFA
qzFz7NG+nuiKBsxyI6SOKPHlBPFVnoZK20iwF4NihU83AhRbgmDYGrbMrvnjJs57
k3eh5Rnx3qMoFbNSr9p1F22jRrc8LeBlMSCjBl1FYBOTUpoFt0ADvMjOiwld88Mx
7XjwnycaR0TDbcX/e6n9gDWNRqITj+NWW5QndHFGqLa5BRcOBIeF8ZeCHASBYFOC
QcqyJfYLc2EKyolChbqqcxHa6zFclFhH6Mg9N7xAvzPVAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback, os, re
    from collections import Counter
    from .gameday import load
    from .digest import write_digest
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        D = load(db)
        P("BUILT", D.get("built_at"))
        games = {G["key"]: G for G in D.get("games") or []}
        pr = D.get("prices") or {}
        for b in D.get("bets") or []:
            G = games.get(b.get("game")) or {}
            P("BET", b.get("kind"), (b.get("label") or "")[:40], "game", G.get("league"), G.get("start"), "n", b.get("n"),
              "prices", len(pr.get(b.get("tk")) or []))
        P("GAMES", len(games), "BETS", len(D.get("bets") or []))
        os.makedirs("/tmp/pgx", exist_ok=True)
        write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        m = re.search(r"<section id='gameday'.*?</section>", h, re.S)
        P("GDHTML", (m.group(0) if m else "none")[:3000])
        scripts = re.findall(r"<script(?: [^>]*)?>(.*?)</script>", h, re.S)
        P("NSCRIPTS", len(scripts), [len(s) for s in scripts])
        open("/tmp/pgx/page_for_probe.html", "w").write(h)
        P("PAGEHTML_START")
        P(h)
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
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
