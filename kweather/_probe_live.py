"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAmh229PktydepGcgNHxTn
+g2LdP+lkeT4SFhxTjVaIR3m3NGxkonByKI8Hkl2H4yJZmpXAHFCKmJbesTt4ZuQ
vfLd2gVd8iFGmPIKEqowqCB3lYqhZxHW/yS6y9jFUmjviSxApepC8ZNlStZv1RdP
mlsReqDuRd0f3i9SizUdCki2JdtFN8KzV6dE/DVa49KcbxbIxpp9YrUpkWoqEU1F
3ViUz5ND12LQQ1X0wo5WyXjYHrt84R1PhcvRAT6IWTKzioovFOjgGyaGv4HT39sm
ZLmUpP8uQVfXOInByhJsup2nrEeKJ/HbJxjnggLqhDKrSHH2XiG5TVbCDMGTTuP9
ADFKSzWWxWotlQmutLpss0Eyyq79a5XxVJOu9oSWv0yEQn7Bk21eIluqPQuvHDsR
LYkmflSEFZfq3ra4Wm37YFY/ZFzwIUpqJWMX5h0gp5qYKZCJs5a/Yza4I/FNYPWG
KjyTj3HlhK2H3ddti+w9d/zbW/R6B6NBC5CC2gB4zDS9AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        P("INJTIME", db.q("SELECT MAX(fetched_at) m, MAX(posted) p FROM injury_reports WHERE league='NBA'")[0]["m"], db.q("SELECT MAX(posted) p FROM injury_reports WHERE league='NBA' AND source='NBA report'")[0]["p"])
        for name in ("Fox", "Wembanyama", "Knueppel", "Coby White", "Garland", "Beal", "Banchero", "Wagner", "Edwards", "Kuminga", "Hachimura", "Derrick Jones", "Holmgren", "Jalen Williams"):
            rows = db.q("""SELECT source, posted, player, team_name, status, note FROM injury_reports
                           WHERE league='NBA' AND player LIKE ? AND fetched_at=(SELECT MAX(fetched_at) FROM injury_reports WHERE league='NBA')""", ("%" + name + "%",))
            P("INJ", name, json.dumps([dict(r) for r in rows]))
    except Exception:
        P("INJERR", traceback.format_exc()[-500:])
    try:
        rows = db.q("SELECT label, ticker, side, price, contracts, status FROM bet_results WHERE (status='open' OR status IS NULL) AND ticker NOT LIKE 'KX2028%' AND ticker NOT LIKE 'KXPRES%' AND ticker NOT LIKE 'KXDSEN%' AND ticker NOT LIKE 'KXIMPEACH%' AND ticker NOT LIKE 'KXENGAGE%'")
        P("OPEN", json.dumps([dict(r) for r in rows]))
    except Exception:
        P("OPENERR", traceback.format_exc()[-500:])
    try:
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        P("HTML " + open(p).read().replace("\n", " "))
    except Exception:
        P("HTMLERR", traceback.format_exc()[-500:])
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
