"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAybHKIU162KJSjwlX0xob
BcsrB1RkWybJXXtLGexl+cpMFa2K9r2ohS1a/85F/b9FpDDTAM4PeZDfHAsHpMhT
iS7p0Ci6R1i6U3L7L5Md9SpnWHbRjz0P2AJlHuOQrKjdemoNlaZ/3h2zYlmkTP4j
4mmx5Kmh4FafNxrreN9VyAwsNvNSvRbCjQjndSEjU4bqomkC78ZbhhJ/cd955Iz4
dUMIazNrAkRx9LMVcRsQ7CrOzrtNJnn6TSVLUK5yLO1xA/EWeXflxcYx57C8uzn9
FFWWgjvWopJUOkI9vIfAnzqkQySxq3RBuJq+UXjEv4wIZY8kt7fZql/s3U5jHhc2
wDXnVR+7JEq68sTN6HFmjViGH6fre3Hqe0Bu7AszaYkOZDlTG5F3ql5at8xl96A9
kYAUHQQv6krvB6pupKMPkV0Ltgzy7R42LjNXJw5nr//9BfVgVjNqrCi9fyNE1rA2
0frKCGWS1G93i3t2ZIRuacw7Ox6xpw5Z9qeNAd0PnH7pAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    try:
        cols = [c[1] for c in db.q("PRAGMA table_info(injury_reports)")]
        out.append("INJCOLS " + json.dumps(cols))
        rows = [dict(r) for r in db.q("SELECT * FROM injury_reports WHERE league='nba' ORDER BY fetched_at DESC LIMIT 400")]
        cav = [r for r in rows if 'Cleveland' in json.dumps(r) or 'CLE' in json.dumps(r) or any(n in json.dumps(r) for n in ('Harden','Mitchell','Allen','Mobley','Garland','Strus','Hunter'))]
        out.append("CAVS " + json.dumps(cav[:40], default=str))
        out.append("INJLATEST " + str(rows[0]["fetched_at"] if rows else None))
        ob = [dict(r) for r in db.q("SELECT * FROM bet_results WHERE status IN ('open','waiting')")]
        out.append("OPEN " + json.dumps([{k: r.get(k) for k in ('label','side','price','contracts','status','ticker','followed_pick','bought_at')} for r in ob], default=str))
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("HTML " + open(p).read())
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:]); out.append("HTML x")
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
