"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3cXGUBKshXaGqyCclGvI
sPkA0K8OHtZtMjOx7N+HtETVD/Unh9x2u/uPtyeUUe9Tc5dAEiqK9B0J4wsjHI83
ze/jHvCpvwbfv1610GQ0Fjb1xqBIcnY6kcbD+OvPuF7NKV6HLFvZ52yhrf9G4Akv
8SmiO5GJL2itrrjoazWcFM22qOWfOwFMdqK+wAJNUtO/EnBwfJlhxY6OnN23n/BW
ZCBKqMlVXOjOUPZ0Sa/aHIfmH1fl/TFlIVKIbqnlYqhRZDe9QvwSvzw2BUj3f8SF
6QcqL5kE3RKbGSox0GmzfJ3mIUu8klhyLt0A/nEQp3gYysEnsWUkwBnTZLGQN5sv
+AiOUgUffGbJPd53FDjIk7yqTPsvUjY9SIqXwJJ9fGBEVJhCCWw6tGNKkJcuUWQ1
iyTMbx+SE1I1cL3jRR0yjIzNeDdV7ZNOTZxPWTgNTFbr2zITLmt1KVGLGgKOmswq
720wXpu3vEh0wQTcoKQc3GEl73kAQshiXPN6StGqRPXRAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, traceback, html as _h
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        from . import digest, page_check
        digest.write_digest(db, cfg, "/tmp/pgx_share.html")
        h = open("/tmp/pgx_share.html").read()
        m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", h, re.S)
        P("MORELINE", _h.unescape(m.group(1)) if m else "none")
        P("BNCOUNT", page_check.betnow_cards(h))
        for pane in ("now", "have", "skip"):
            for chunk in h.split(f"data-pane='picks:{pane}'")[1:]:
                part = chunk.split("data-pane='picks:", 1)[0]
                for card in part.split("<details class='pick prow")[1:]:
                    t = page_check.page_text("<details class='pick prow" + card.split("</details>")[0])
                    ck = re.search(r"data-ck='(\w+)'", card[:400])
                    nm = t.split(" New ")[0][:60].strip() if " New " in t else t[:60]
                    sh = re.findall(r"(Buy (?:Yes|No) \d+ shares?|Add [\d.]+ more[^·]*· you have [\d.]+ of \d+|Hold · you have [\d.]+ of \d+)", t)
                    tags = [x for x in ("Small gain", "Ahead", "Losing: move to practice?") if x in t[:400]]
                    P("CARD", pane, ck.group(1) if ck else "-", nm, sh[:2], tags)
        P("PAGECHECK", page_check.check(getattr(digest, "_LAST_G", None) or {}) if False else "see log")
    except Exception:
        P("ERR", traceback.format_exc()[-800:])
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
