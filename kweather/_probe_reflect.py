"""TEMP probe (deleted after): numbers for the Reflect tab mockup. Output is encrypted with a
one-time public key, so only ciphertext reaches the public log."""
import base64, json, os
from collections import defaultdict

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3h5z6FhyNLTfDsYV1MMi
AvgMsFklHzkm4SAICE7Cw7vYj+scRNF/kmeJmzVAYNf051xQfWtJkBPLlNXOgKiD
TRUhZIf2W457z1W8XJFf1UySkgDlfRJR2pITg4Us4p5nMAG3r3o0SbCsQD9P9EZ1
4R6kBDi4bv0g30b04QmxFwuDzP2B5gjEKC/a+8bDnX2Kadb9J6iV1y5ndkRHDTHA
LClfrOZmwvJvQz+VvE+34Ad6uOXcqfjbzQoTQ3HSzIWOLcfesOlBGG5SOkR5xrW0
dSF/2GJOIdZulyJbWBa/ksXH4JfCikkkA41AX/9wx5TFk6km9+zWQr6e7WA/vReq
4nrHTKdGtaZ8QFoIGbtIXVNhcbiFJ9UWpaZh8LJ0jo53qJI4y7bt/NUoyWfu9kgB
FQe2wWy7BaE3BsoRjxOiy8GG3jFHfsXwwCFIsoqLwB810u3TyFgu1+ph1O/YKfH5
5whfbRFoEvJ9mSQGOTp3Bnge5dbw+mo7kdZFwTTbMVEhAgMBAAE=
-----END PUBLIC KEY-----"""


class AsOf:
    def __init__(self, db, cut):
        self.db, self.cut = db, cut
    def q(self, sql, args=()):
        rows = self.db.q(sql, args)
        out = []
        for r in rows:
            k = r.keys()
            if "settled_at" in k and r["settled_at"] and str(r["settled_at"]) > self.cut and r["result"] in ("won", "lost"):
                continue
            if "created_at" in k and r["created_at"] and str(r["created_at"]) > self.cut:
                continue
            out.append(r)
        return out
    def x(self, *a, **k):
        return None
    def commit(self):
        pass
    def __getattr__(self, n):
        return getattr(self.db, n)


def run(db, cfg):
    from datetime import datetime, timezone
    from . import learning as L
    res = {}
    rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL")
    for day in ("2026-12-14", "2026-12-15", "2026-12-16"):
        by = defaultdict(list)
        for r in rows:
            if str(r["market_date"] or "")[:10] == day:
                why = L.practice_reason(r, cfg)
                by[why or "__live__"].append(r)
        res["day_" + day] = {k: L._pick_stats(v) for k, v in by.items()}
        res["setl_" + day] = {k: [str(r["settled_at"])[:16] for r in v][:3] for k, v in list(by.items())[:3]}
    for tag, cut in (("A", "2026-12-16T11:00:00+00:00"), ("B", "2026-12-15T11:00:00+00:00")):
        now = datetime.fromisoformat(cut)
        adb = AsOf(db, cut)
        try:
            ps = L.practice_summary(adb, cfg, now)
            res["ps_" + tag] = {"groups": {k: {x: v.get(x) for x in ("n", "won", "pnl", "avg_cents", "label", "days", "need_days")}
                                           for k, v in ps["groups"].items()},
                                "last_day": ps["last_day"], "live": ps["live"], "practice": ps["practice"], "ever": ps["ever"]}
        except Exception as e:
            res["ps_" + tag] = "err " + repr(e)
        try:
            kh = L.kind_health(adb, cfg, now)
            res["kh_" + tag] = {k: {x: v.get(x) for x in ("name", "n", "won", "pnl", "avg_cents", "label", "live", "days", "need_days")}
                                for k, v in kh.items()}
        except Exception as e:
            res["kh_" + tag] = "err " + repr(e)
    try:
        b = db.q("SELECT day, status, pnl, price, contracts, fees, followed_pick, graded_at FROM bet_results")
        agg = defaultdict(lambda: {"n": 0, "won": 0, "lost": 0, "sold": 0, "open": 0, "pnl": 0.0, "paid": 0.0})
        for r in b:
            d = str(r["day"] or "")[:10]
            if d < "2026-12-13":
                continue
            who = "app" if r["followed_pick"] else "own"
            a = agg[d + "|" + who]
            a["n"] += 1
            st = r["status"] or "open"
            a[st if st in a else "open"] += 1
            a["pnl"] += float(r["pnl"] or 0)
            a["paid"] += float(r["price"] or 0) * float(r["contracts"] or 0) + float(r["fees"] or 0)
        res["bets"] = dict(agg)
        res["bets_all"] = {"n": len(b), "pnl": sum(float(r["pnl"] or 0) for r in b if r["status"] in ("won", "lost", "sold"))}
    except Exception as e:
        res["bets"] = "err " + repr(e)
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
