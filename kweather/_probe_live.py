"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA01lHMUHECSsmST0GnT1j
LFWIjRvV4eHD05/K+1UVkEc1nw5feofmm6TFZL6g88v8uoNG5/S6MDP4tNDNHU0l
vw8YxHkI+EyHhu97fakDyXbnesJwHDDIiKYJoMCf3iKPCtWiKRBxr+otkjQRmz/R
uDRASZ4X3yOILlecGPI/xVZexKHKqHGLici6fE3zv/DmbeT56EJhzhkaXRM1DB9s
wa4f9cNDF68F2W94kOYgySXkEoekFoBQcYkV48Ig5bMXNeXrT4BZ4/JTHFmzK5CV
YCaAUi9k4I4rv7zT5gVFmv0FDWYN33fq07w63XOCZ+saulwGFzNKwk1GUW8Gk05I
F/bhS+F8YEwGCAiMQ44B5oXFeb39+ICNE026M1YZs8G+FPW57NNaYMAz77akSkKy
KFb7zCvA0pxD6TUPHfMO3hQ52u36cXkjrtYlHVmzIjrUOT3SNQ7wtrnWRnyKqsTe
ZwNg1RSDDueRKV62UZsuRXnV4HfXvkQ7VfO0mBoN2DdrAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json, sqlite3
    out = ["START"]
    try:
        from .fees import taker_fee_total, fee_per_contract
        f1 = lambda p: taker_fee_total(float(p), 1)
        f10 = lambda p: round(fee_per_contract(float(p), 10), 6)
        rows = db.q("SELECT price, fees, contracts, source, status FROM bet_results WHERE contracts=1 AND price>0 AND price<1")
        c = {"n": 0, "nofee": 0, "zero": 0, "eq1": 0, "eq10": 0, "other": 0, "sum_real": 0.0, "sum_f1": 0.0, "sum_f10": 0.0}
        odd = []
        for r in rows:
            c["n"] += 1
            if r["fees"] is None:
                c["nofee"] += 1; continue
            fr = round(float(r["fees"]), 4); a, b = f1(r["price"]), f10(r["price"])
            c["sum_real"] += fr; c["sum_f1"] += a; c["sum_f10"] += b
            if fr == 0: c["zero"] += 1
            elif abs(fr - a) < 0.0001: c["eq1"] += 1
            elif abs(fr - b) < 0.0011: c["eq10"] += 1
            else:
                c["other"] += 1
                if len(odd) < 12: odd.append([r["price"], fr, a, b, r["source"]])
        out.append("FILLS " + json.dumps(c) + " ODD " + json.dumps(odd))
        from .learning import kind_health
        kh0 = kind_health(db, cfg)
        mem = sqlite3.connect(":memory:"); db.conn.backup(mem); mem.row_factory = sqlite3.Row
        from .storage import DB
        db2 = DB(":memory:"); db2.conn = mem
        for r in db2.q("SELECT id, price FROM picks WHERE price>0 AND price<1"):
            db2.x("UPDATE picks SET fee=? WHERE id=?", (f1(r["price"]), r["id"]))
        kh1 = kind_health(db2, cfg)
        for k in sorted(set(kh0) | set(kh1), key=str):
            a, b = kh0.get(k) or {}, kh1.get(k) or {}
            out.append("KIND " + json.dumps([a.get("name") or b.get("name"), a.get("live"), a.get("n"), round(a.get("pnl") or 0, 2),
                round(b.get("pnl") or 0, 2), a.get("label"), b.get("label"), a.get("behind"), b.get("behind")]))
        tot = db.q("SELECT COUNT(*) n, SUM(fee) f FROM picks WHERE result IN ('won','lost') AND price>0 AND price<1")[0]
        tot1 = db2.q("SELECT COUNT(*) n, SUM(fee) f FROM picks WHERE result IN ('won','lost') AND price>0 AND price<1")[0]
        out.append("PICKFEES " + json.dumps([tot["n"], round(tot["f"] or 0, 2), round(tot1["f"] or 0, 2)]))
        from .settle import PRACTICE_TABLES
        for t in list(PRACTICE_TABLES[1:]) + ["exec_test", "hourly_live", "longshot_trials", "combo_test", "game_line_picks", "tennis_trials"]:
            try:
                cols = {r["name"] for r in db.q(f"PRAGMA table_info({t})")}
                if not cols or "price" not in cols or "result" not in cols:
                    out.append(f"TABLE {t} skip {sorted(cols)[:12]}"); continue
                rs = db.q(f"SELECT price FROM {t} WHERE result IN ('won','lost') AND price>0 AND price<1")
                d = sum(f1(r["price"]) - f10(r["price"]) for r in rs)
                out.append(f"TABLE {t} n={len(rs)} extra_fee_per_share_total={d:.2f}")
            except Exception as e:
                out.append(f"TABLE {t} err {type(e).__name__}")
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
