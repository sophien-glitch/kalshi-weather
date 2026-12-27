"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsMtnL6As2gE6NjSRtJ/i
cY5h1eUNQ8s0DHYYs3EoLf2p5qgXZFu+S1ANuCY01rD/3o/dd6YpOE28cdFEQJo8
w0qLlPYScLdHVlSRz684KBTOupF+1E5Dtjd6yUCDu/QwSoa5yNmOXK8vmLDf5qUm
VieIRCkJ1uR6JumA4IEFBb002CZQF4tEozaEFC8y976YKbykSDXevk/XgF5+axy3
J0iKG4VTVu6V84fBRaioPqxlqJDr0BBMu300tkwKObXOIuhI5ox+3Hs3T6IiDqtK
G1h+ZlGFGeLff5bSySzRfJIou9sU8PpVo0+Bpkvg0d6MRKIm08IPsAr+f2NriNWS
+QWcOCtqJJqgNOHrsp/utkC62AsII2Tyco6RzP262ne69AIGwGIozlNYhQKYGI0b
68Zh0YA6V3BuYJxD4i74e2msVBW4FohBvrf0zwPA+/pJP5AJR1sEGgxxM5dAf4zj
7qRSwolQ197yn0GffZN2uBaP/GDHu8aUBz01B/So/XznAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, re
    out = []
    try:
        s = db.q("SELECT COUNT(*) n, SUM(home_score IS NOT NULL) k FROM bet_scores")[0]
        out.append(f"SCORES rows={s['n']} found={s['k']}")
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        h = open(p).read()
        txt = lambda m: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m))
        out.append("SCORELINES " + " | ".join(sorted(set(re.findall(r"Score then: [^<]*", h)))[:8]))
        out.append(f"SCORECOUNT {h.count('Score then:')}")
        i = h.find("Waiting order")
        for m in re.finditer(r"Dec \d+ to (?:Dec |Jan )?\d+", h):
            out.append("RANGE " + txt(h[max(0, m.start()-120):m.end()])[-170:])
        out.append(f"DASH {h.count('Score then: –')}")
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
