"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAh0L+jqJIk65CdPww0czF
f3qDMyl3wciai/fUvDK01d9GDAIXAk1SEGXd17U+JFNv7YTyGkl9r7SdgIa5evbh
QKSxNC5DcAbNtwkWaRcH73ppjRRv7k/5MPB5Ntdx+B4tPLdMwhkNCRmHp2Qr4+DE
E8uHGmTCdIP94eD6cHBw8eFJ202EcFW2tTnROmUPum/ctzCoIC9oEVl2BeekQxAa
Ri/q5U4t+eb+4gFm+frAc6muxXnjkLxRyZGX9WR2K/twO3L0oHSvNxb3ihW2/g0x
RyfKmSIe/FAH5jkA1gxg+atmj+T+eG12AYn5Xrw9DcaTaDoWpVsJYz1LDKq2Ify6
ZKGtguHdYjqSM7hfOuw/148RNzTmTqhqXrNLkiN1sPYTZGv2/VU0NMxhzHkM5jgN
Ow5ZbdfJxMnn/nQ7optkvM4lKxwxQviG/vl2I6rHu3B78addi0yWexnNYeLMdDMc
X9pq+DRRReynrBZwg1jsUyDdpgz8vCAgb9PeaFJ4eFHLAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback, unicodedata
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        P("READS", [r["f"] for r in db.q("SELECT DISTINCT fetched_at f FROM props_lines WHERE league='NBA' AND fetched_at >= '2026-12-26T14' ORDER BY f")])
        P("OPEN", [((r["label"] or "")[:50], r["side"], r["contracts"]) for r in db.q("SELECT label, side, contracts FROM bet_results WHERE status='open'")])
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = unicodedata.normalize("NFKC", page_check.page_text(h))
        P("TOP", txt[:230])
        j = txt.find("Today Sat Dec 26")
        seg = txt[j:j + 120000] if j >= 0 else ""
        starts = [m.start() for m in re.finditer(r"[A-Z][\w.'\u00C0-\u024F\- ]+ \([\w .]+\): \d+\+ [a-z ]+? (?:New )?(?:🏀 NBA|🏈 NFL) · ", seg)]
        for i, s in enumerate(starts):
            card = seg[s:starts[i + 1] if i + 1 < len(starts) else s + 3000]
            head = re.match(r"(.+?) (?:New )?(🏀 NBA|🏈 NFL) · ([\d:]+ [AP]M)", card)
            buy = re.search(r"Buy (Yes|No) (\d+) shares? pay up to (\d+)¢", card)
            ch = re.search(r"(\d+)% chance", card)
            held = "You bet this" in card[:800] or "You have this" in card[:800]
            warn = [w.strip()[:140] for w in re.findall(r"⚠️[^⚠]{0,160}", card)]
            inj = re.findall(r"[^.]{0,80}(?:questionable|probable|doubtful|Out for|sat out|limited)[^.]{0,80}\.", card)
            drop = re.search(r"Dropped off[^.]{0,90}", card[:400])
            P("CARD", head.group(1) if head else card[:60], "|", head.group(3) if head else "", "|", buy.groups() if buy else None, "| chance", ch.group(1) if ch else None, "| held" if held else "", "| drop:" + drop.group(0) if drop else "", "| warn:", warn, "| inj:", [x.strip()[:160] for x in inj][:3])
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
