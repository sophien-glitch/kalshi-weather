"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA2wxv/2OfGbIXmDE1w/LL
Iw89zoidiKDc6gDlbtyVGGQbuoj84a13jWk5WXvS6IuC5FyxuT7QrKUlBMVgengM
X/cQ4a8gYDFrbnw+/60KYlBTIbW1IeU7mLLtaBYYYO2YwgZBa6YhXVJKh1GI983N
lwe7egSEIg3CCJl1wkVBUif1HYKU30v/ECDoPFHzPS6rLSXVUSOVt7/ygE0kwDv1
Uq9suSw+jgPthbpe2LcZbG2Q316OhvHCZDRcB+/XFrPwFbnXtjelwXd1L1ZYLbcM
uBXa7VE5CZAUQ+fsPcFKhb5j9fX9Vr6DW9Ib7cttWhgjMzu8IKGzWCxlq1XsgJ3X
5jySJvk4r2jIKm5LhHh60Vjf5EgCHxf/FVz8eOd+oHLo0SMFxaQVMMIG1ehhVcYK
CyydFLyUaVx2sm05mMgnnxJQeZUdVrCy6EDd8DLGJyRMQVb7qnUyUN4LRt7VJXML
XnMcoj61c8nCR8CIuhpPSSX58gcJucXUIZmWjd4eQ4tZAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        from .learning import practice_summary, kind_health
        ps = practice_summary(db, cfg)
        for k, st in sorted((ps.get("groups") or {}).items()):
            P("GROUP", k, "|", st.get("span"), st.get("weekly"), "first=%s" % st.get("first"), "days=%s" % st.get("days"), "n=%s" % st.get("n"))
        for k, st in sorted(kind_health(db, cfg).items()):
            P("KIND", st.get("name"), "|", "live=%s" % st.get("live"), st.get("span"), st.get("weekly"), "first=%s" % st.get("first"), "days=%s" % st.get("days"), "n=%s" % st.get("n"))
    except Exception:
        P("ERR", traceback.format_exc()[-800:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        i = h.find("Ideas being tested</div>"); j = h.find("Experiments</b>", i)
        for m in re.finditer(r"<details class='fold2 ptest'>.*?</details>", h[i:j], re.S):
            t = page_check.page_text(m.group(0))
            P("TCARD", t[:700])
        for a, b in (("Bet now picks kept after the game starts", 1500), ("NBA points Yes close to the player", 1200), ("NBA points No, home vs away", 1500), ("Player picks: shown early vs late", 1500)):
            k = h.find(a)
            P("ROW", page_check.page_text(h[k:k + b * 3])[:b] if k >= 0 else "MISSING " + a)
        k = h.find("NBA points Yes close to the player's average</span>")
        P("PRACROW", page_check.page_text(h[k - 200:k + 3000])[:900] if k >= 0 else "MISSING")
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
