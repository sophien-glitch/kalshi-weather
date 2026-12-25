"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4yB/XOBrCiqg+EyEmCPB
dKN3WKxy3qahE6V2w1LSXClbf7TIGSoss1NxF6F/A005MUVtNufyUevuXY5BkB5S
7CTR5S1kD8vbhE9mCUg+eVYvQSY4PcV0Za7OKiBghgiOiZPda0BGCJ2lZkBAQXgZ
2hwt21XQNT2QrJjnnN8iWXg+EfL+qVPBL2ZAQrNWz8a0h12dF5GLbhpE+FPQqQu1
x1/QlLAhgumSbURBTSxBTma9GVo22XjRgwCckKjH4UTHNO7iMM/NiuhKCzGJ7t0q
0ZuaNfhph+SXbSJscbqpLndznF56bQunrid7hNa4ACQmSpUIQYG9L4MIzJaD+scg
54lHxWog02vVmNnF2Y3ZKgsLGIUYMEyVWYdRVSlfoc1XFOMl+ezIU6mv7+cmZcMZ
TQPufbLtrRf/FeKxgFdiO8hejI4RLDCDjix7E7rJ6TKsW4VeLRVXBsu7oB4eelAv
CpE0MquJ5MgiJjIfNphxi6CTcZ+fDtI+BY7sWhPf+Vp5AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import copy, os, re, traceback
    from . import digest, page_check, closing
    from .learning import practice_reason
    out = []
    try: closing.use_db(db)
    except Exception: pass
    try:
        mine = digest.my_positions(db)
        runs = db.q("SELECT DISTINCT run_id FROM evaluations ORDER BY run_id DESC LIMIT 4")
        allp = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks")}
        for rr in runs:
            rid = rr["run_id"]
            st = db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"]
            rs = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=2 ORDER BY prob DESC, ev_cents DESC", (rid,))
            def why(n):
                if digest.is_hidden(n, cfg): return "hidden"
                if digest._have(mine, n): return "held"
                if closing.practice_only(n, cfg):
                    p = allp.get((n["ticker"], n["side"]))
                    return "practice:" + str(practice_reason(p, cfg) if p else "?")
                return "bet"
            ws = [why(n) for n in rs]
            out.append("RUN %s %s flagged2=%d bettable=%d top8=%s" % (rid, st, len(rs), ws.count("bet"), ws[:8]))
            if rr is runs[0]:
                for n, w in zip(rs, ws):
                    if w == "bet": out.append("BET %s %s %.3f %s" % (n["ticker"], n["side"], n["prob"], n["price"]))
                pk = db.q("SELECT ticker, side, price, prob, flagged FROM evaluations WHERE run_id=? AND flagged=1", (rid,))
                for n in pk: out.append("PICK1 %s %s %.3f %s" % (n["ticker"], n["side"], n["prob"], n["price"]))
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/a.html"); h = open("/tmp/pgx/a.html").read()
        i = h.find("<section id='picks'>"); k = h.find("</section>", i)
        t = page_check.page_text(h[i:k])
        out.append("HEAD " + t[:500])
        for m in re.finditer(r"([A-Z][A-Za-z\.'\- ]{2,40} \([A-Za-z \.]+\)): (\d+\+ [a-z]+)(.{0,400}?)Buy (Yes|No) (\d) shares? pay up to (\d+)¢", t):
            ch = re.search(r"(\d+)% chance", m.group(3)); tm = re.search(r"· ([\d:]+ [AP]M)", m.group(3))
            out.append("CARD %s: %s | %s | %s%% | %s %s | %s¢" % (m.group(1), m.group(2), tm.group(1) if tm else "?", ch.group(1) if ch else "?", m.group(4), m.group(5), m.group(6)))
        j = t.find("more passed"); out.append("MORE " + t[max(0, j - 40):j + 60])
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
