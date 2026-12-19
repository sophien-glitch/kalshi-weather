"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAzo1Eo4OVjS7WsMPErMx/
F8UMe0/m+RLyMkRQrkfFcME6wsFV/v6Y2QFztYmdi8L/I3chyT7x6eB55n2mndoo
In22UC6DhFvpXXDqSelInf+D0G13E6rQzl9+EDO+oDqTPDiaESeX0MIbekMR7YF/
3wFYhOvWXQ9TJllVGF5yYz5GCJjmX0eUnqx2JVPyVFXVV6H1DHcA0GVMUJnglnsH
y9tAcBUnf8fC45T+rzhAmqf+QzM/GkkYTg1Nu+9Azphb2eXR49zGCWDYtMv2A8Cj
zzFf9zznq+s+0olXgUgvrwLYyY/iPzl5QrgB0CGnkgWYsAIgBUU6sXxM0n4+XpyB
3C2pDYKxZaHZAKq65LhYrG+RTwdzR6WngaKedCYdWVCLk4mFCzan8d1HEAd0UAf5
5HIKsGRhSXtusAHUToJAFp0Whx8EnkLCgP614Oq2TWhU4AI5h1YLpYo9V7sb0iHP
VS4YH36YtkctmuK8PRg9MAYha/XIMl63lMxSRmO4Rl0BAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    from . import learning as L
    from .closing import odds_age_hours
    from .fees import taker_fee_total
    out = []
    allp = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND market_date >= '2026-11-28' AND category='props' AND ticker LIKE 'KXNBA%'")
    grp = [r for r in allp if L.practice_reason(r, cfg) == "NBA props on sportsbook odds over 3 hours old"]
    tot = {"n": 0, "w": 0, "first": 0.0, "fresh": 0.0, "dprice": 0.0, "dprob": 0.0}
    for r in grp:
        evs = db.q("""SELECT evaluated_at, odds_at, price, prob, flagged FROM evaluations WHERE ticker=? AND side=?
                      AND evaluated_at > ? AND flagged IN (1,2) ORDER BY evaluated_at""", (r["ticker"], r["side"], r["created_at"]))
        fresh = next((e for e in evs if (odds_age_hours(e) is not None and odds_age_hours(e) <= 3)), None)
        if not fresh:
            continue
        won = r["result"] == "won"
        a = (1 - r["price"] if won else -r["price"]) - (r["fee"] or 0)
        b = (1 - fresh["price"] if won else -fresh["price"]) - taker_fee_total(fresh["price"], 1, 0.07)
        tot["n"] += 1; tot["w"] += won; tot["first"] += a; tot["fresh"] += b
        tot["dprice"] += fresh["price"] - r["price"]; tot["dprob"] += (fresh["prob"] or 0) - (r["prob"] or 0)
        if tot["n"] <= 12:
            out.append("PAIR %s %s created=%s odds=%s age=%.1f | fresh at=%s odds=%s price %.2f->%.2f prob %.3f->%.3f %s" % (
                r["ticker"][-26:], r["side"], r["created_at"][5:16], str(r["odds_at"])[5:16], odds_age_hours(r) or -1,
                fresh["evaluated_at"][5:16], str(fresh["odds_at"])[5:16], r["price"], fresh["price"], r["prob"] or 0, fresh["prob"] or 0, r["result"]))
    out.append("TOT " + str({k: round(v, 3) if isinstance(v, float) else v for k, v in tot.items()}))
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
