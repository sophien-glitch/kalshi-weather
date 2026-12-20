"""TEMP probe (deleted after): Record numbers and look findings after the Dec 20 build, encrypted."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtDjiwN1ErnKXrqjF6CL/
qPcoC/fRBiTZrgz7VQF7ZtJZX56WDs+prnVneD+/NIrYfj+tiEwdKVyNcq3Ug9KU
0uH2WmkCga/+GItldcCPXKnha75r1+Z+X7lPwsP58KMtVi3dOOIO6orcqjULNwAs
A4SHKQovdvOVwC5UA5AxoiRPFWpFV/VSJl131MD5F8grDFGNH4JPa7tjXFkeMdwq
eHWV8ADRhsALQSyCicw6nd1P/ke2Yp1r4TZIpAk7frzddhPBGGFyB1TuR3DcB/Xf
VGrwLBcxHiIIfBA3vqd0jbFTuKHx1vUBM9Sy/dnFO+q6lF1QK5UtlIqxYCQa0QDU
6hp4y8EWJ0j0N1X4l5T2lfKqU7uQPuLXUsxk6WwmqV5YHdayUKeN27k0opQ/SfM4
Pt7V35ONEQRhL/9rVGlzvaFrxH0pSvewW7uOsSPTQNYuh6JaFa+7nm3uEDwq1GFF
grcLS7KMSkDYk4mqx5EhZIO7Q5C+R49ZdJYHFg6KU4HtAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import re
    from . import learning
    from .page_check import page_text
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    kh = learning.kind_health(db, cfg)
    for k, st in sorted(kh.items(), key=lambda kv: str((kv[1] or {}).get("name"))):
        if st and st.get("live"):
            P("KIND", st.get("name"), st.get("n"), "%+.1f" % (st.get("avg_cents") or 0), st.get("label"))
    ps = learning.practice_summary(db, cfg)
    for k, st in sorted((ps.get("groups") or {}).items()):
        P("GROUP", k, st.get("n"), "%+.1f" % (st.get("avg_cents") or 0), st.get("label"))
    for key in ("live", "practice"):
        s = ps.get(key) or {}
        P("SUM", key, s.get("n"), "%+.2f" % (s.get("pnl") or 0))
    P("MOVED", db.q("SELECT COUNT(*) n FROM picks WHERE betnow_at IS NOT NULL")[0]["n"])
    from .digest import write_digest
    path, g = write_digest(db, cfg, "/tmp/probe_page.html")
    html = open(path).read()
    depth, stack = 0, []
    for m in re.finditer(r"<details\b[^>]*>(?:\s*<summary[^>]*>(.{0,120}))?|</details>", html, re.S):
        if m.group(0).startswith("</"):
            if stack: stack.pop()
        else:
            stack.append(page_text(m.group(1) or "")[:60])
            if len(stack) > 1:
                P("NEST", " > ".join(stack))
                break
    words = page_text(html)
    for m in re.finditer(r"(?<![\d.,:/#\w-])(\d{4,})(?![\d:.,]\d|\w)", words):
        if 2020 <= int(m.group(1)) <= 2030:
            continue
        P("NUM", words[max(0, m.start() - 80):m.end() + 40])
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
