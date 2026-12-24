"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAr/NCLULTQA0Dd0AyvDoW
GdEOzYeOXMRwQNEBwUspLca8Ahu/lnB2ekQvMlOQqWfES6Ts9FgeXZwa9YbsiBG7
N0zQ2/+e+4WgOtOm/cGQMyXtFq2D/RFnd08kSN8czbVGPYDHhWL4T36pctG4cxDW
Wf/fb80CGPglvO5yrLoBB2A3gM4xxhnrMuXw9zjCSv0kpf6G9lJUjC3oUGdpYfNn
ji/VC7KrtzYZh14kTFHMGoscn4Di6gKui9awgntYoJQVauulUs+P1QCUBTLfYEO0
G3kGsZ8ztVVGxI4LtA/D41IMeD9RXQMBeZ7tXBvQYhpX+G9XMYrakEnV+qKKRKBG
l0SUOVAf4CFhSEe299PAxaoONtR0RdOiNmXTEEbTnAfA77e2+XiHIfPMcZ3VLPKW
y1piTP3HMRppI4zZmNN5LorAdxXU6rSp2BCYBcmPdX3SDoKsAOvEOh55ZSq0l+7N
NjDj6HnyWs4eoXAsC4bbGRdCUo6/r6LmujUCZJVYhujHAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, re, traceback
    from collections import defaultdict
    from .closing import _eastern_date
    from .learning import practice_reason, _pnl
    from . import split_tests
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        s = split_tests.stats(db, cfg)
        for t, d in s.items():
            for w, x in d.items():
                for k, v in x.items():
                    P("SPLIT", t, w, k, "n=%d won=%d pnl=%+.2f open=%d c=%+.1f" % (v["n"], v["won"], v["pnl"], v["open"], v["avg_cents"]))
    except Exception:
        P("S ERR", traceback.format_exc()[-600:])
    # Variants, history Nov 20 to Dec 23
    try:
        rows = db.q("SELECT * FROM picks WHERE category IN ('weather','props') AND created_at >= '2026-11-20' AND result IN ('won','lost') AND price IS NOT NULL")
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            day = _eastern_date(r["created_at"]) or ""
            md = str(r["market_date"] or "")[:10]
            for dk, dv in (("created", day), ("market", md)):
                if not ("2026-11-20" <= dv <= "2026-12-23"):
                    continue
                if r["category"] == "weather":
                    ca = r["contracts_available"]
                    side = "null" if ca is None else ("deep" if ca >= 50 else "thin")
                    x = g[("wx", dk, side, str(r["ticker"]).split("-")[0][:7])]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += _pnl(r)
                    x = g[("wx", dk, side)]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += _pnl(r)
                elif r["side"] == "yes" and str(r["ticker"]).startswith("KXNBA"):
                    m = re.search(r"(\d+) sportsbook", str(r["reason"] or ""))
                    n = int(m.group(1)) if m else -1
                    b = "none" if n < 0 else ("1" if n < 2 else ("2-3" if n < 4 else "4+"))
                    pr = practice_reason(r, cfg)
                    for pk in ("all", "prac" if pr else "betnow"):
                        x = g[("nba", dk, pk, b)]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += _pnl(r)
        for k, x in sorted(g.items()):
            P("VAR", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("V ERR", traceback.format_exc()[-600:])
    try:
        from . import digest
        digest.write_digest(db, cfg, "/tmp/pgx/today.html") if False else None
        import os
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        for key in ("Stopped: no new picks", "Weather where 50+ shares are on offer", "NBA Yes props with 4+ sportsbooks"):
            i = h.find(key)
            P("HTML", key, i)
        for a, b in (("Stopped: no new picks", 2500),):
            i = h.find(a)
            if i >= 0:
                P("SNIP", re.sub(r"<[^>]+>", " | ", h[i:i + b]))
        for key in ("<summary><b>Weather where 50+", "<summary><b>NBA Yes props with 4+"):
            i = h.find(key)
            if i >= 0:
                j = h.find("</details>", i)
                P("CARD", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", h[i:j])))
        i = h.find("Judged: behind, stays practice")
        P("BEHIND", h[i:i + 60] if i >= 0 else "none")
        from . import page_check, look_check
        P("WORDS", [p for p in page_check.text_problems(h)][:10])
        P("LOOK", look_check.lines(h))
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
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
