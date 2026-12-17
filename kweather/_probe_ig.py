"""TEMP probe (deleted after): in-game practice snapshots, encrypted with a one-time public key."""
import base64, json
PUB = open(__file__.replace("_probe_ig.py", "_probe_ig.pub"), "rb").read()

def run(db, cfg):
    res = {}
    try:
        rows = db.q("""SELECT s.*, t.result FROM ingame_snaps s LEFT JOIN settlements t
                       ON t.ticker=s.ticker ORDER BY s.snapped_at""")
        res["snaps"] = [{k: r[k] for k in r.keys()} for r in rows]
    except Exception as e:
        res["err"] = str(e)[:300]
    try:
        from . import ingame
        res["stats"] = ingame.stats(db)
    except Exception as e:
        res["stats_err"] = str(e)[:300]
    data = json.dumps(res, default=str).encode()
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
