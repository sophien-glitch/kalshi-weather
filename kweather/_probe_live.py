"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxHrNuNIBHEQrge5h5dls
NP2HyY/FzPR4WdXBlWXdH3NG+dSo1t4pLxICFbIRVV4QiLVga701H/xAxXrVooPe
hJEq/F9wu1Sab/qgIcU/2a7iEaoRmQSUJL0y3J1qCy3tzZYH5Y2sAG/zl/KZtSLS
YT4p61ZOoonFz3YjOi3rNyxRcCvC0egfbKdooBnLqaP98YaZVrAD4eWtfDUQq6vi
A79PislGOUljjdN9yVnEaFV4pszZouhiYTle5Eb3bAQxrfzHSwXEqpeRJGDEXqQp
ElKXZrhleKqe7WYloTWu/0GxGNt8nYFWr4EppbuZEDnSM9ecGws9/DsCzvyerVah
qBdlEOB7yBcKvso6idw2TQc9uSYIbGwlP6VKnP8e6zZ/+dx0I5lB16BUhW15DvOO
ni8f7c1MwtM4vqVJxxHVSknASpanuE00d7vO6sd4EghkJ8qJEOPuuxCMsNuoYw8r
FiDd47+NfuOT9wwM1RHaKmuQGVdgAxKWpv5ATe7hHaTZAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    from collections import Counter
    out = ["START"]
    try:
        from . import learning
        from .fees import taker_fee_total
        orig = learning.stats
        def cap(rows):
            st = orig(rows); st["_rows"] = [dict(r) for r in rows]; return st
        learning.stats = cap
        kh = learning.kind_health(db, cfg)
        learning.stats = orig
        near = lambda p: max(0.01, round(0.07 * p * (1 - p) + 1e-9, 2))
        upf = lambda p: taker_fee_total(p, 1)
        allfee = db.q("SELECT price, fee FROM picks WHERE result IN ('won','lost') AND price>0 AND price<1")
        d_up = sum(upf(float(r["price"])) - float(r["fee"] or 0) for r in allfee)
        d_near = sum(near(float(r["price"])) - float(r["fee"] or 0) for r in allfee)
        nullfee = sum(1 for r in allfee if not r["fee"])
        out.append("ALL " + json.dumps({"n": len(allfee), "fee_missing_or_zero": nullfee, "d_up": round(d_up, 2), "d_near": round(d_near, 2),
                                       "per_pick_up_c": round(d_up / len(allfee) * 100, 3), "per_pick_near_c": round(d_near / len(allfee) * 100, 3)}))
        for k, st in kh.items():
            rows = st.get("_rows") or []
            if not rows: continue
            pr = [float(r["price"]) for r in rows]
            fs = [float(r["fee"] or 0) for r in rows]
            md = sorted(str(r["market_date"])[:10] for r in rows)
            p0 = sum(learning._pnl(r) for r in rows)
            r1 = [dict(r, fee=near(float(r["price"]))) for r in rows]
            r2 = [dict(r, fee=upf(float(r["price"]))) for r in rows]
            s1, s2 = orig(r1), orig(r2)
            lab = []
            for s in (s1, s2):
                x = dict(st); x.update({kk: s[kk] for kk in ("n", "won", "pnl", "z", "avg_cents")})
                x.pop("_rows", None)
                lab.append(learning.rule_label(x, st.get("live"), st.get("days"), st.get("need_days")))
            out.append("KIND " + json.dumps({"name": st.get("name"), "n": len(rows), "span": [md[0], md[-1]], "price": [min(pr), max(pr)],
                "stake": dict(Counter(r.get("stake") for r in rows)), "fee0": sum(1 for f in fs if f == 0),
                "avg_fee_c": round(sum(fs) / len(fs) * 100, 3), "avg_near_c": round(sum(near(p) for p in pr) / len(pr) * 100, 3),
                "avg_up_c": round(sum(upf(p) for p in pr) / len(pr) * 100, 3),
                "pnl_shown": round(st["pnl"], 2), "pnl_same_rows": round(p0, 2), "pnl_near": round(s1["pnl"], 2), "pnl_up": round(s2["pnl"], 2),
                "label": st.get("label"), "label_near": lab[0], "label_up": lab[1]}))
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
