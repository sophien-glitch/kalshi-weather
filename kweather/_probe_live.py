"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAl358W+5xP3WGsCow2jeJ
KFYZ70i5wFjgf9KE+axGqYyhZXjojoDTLTqW39s6Rb2RJjoqGcu/t5Hr6aR7FRK4
Rst0ckYuIA9hMPyGjShs7hHGEHX7MtoCFT3WOV45oaUf3Z+4yJp3wgbat6/teZb8
yLsMmD8JQ+4CC8igrIf9Qiqjk3Q4BBBokdkC9DUMzgCUHfWxPF3Bw1rH0Y5+aV4H
kPxsjbSajc5mbGBvvZOToR/alaRBrSavoyZi3EFyNBTioXbndzF7onuljHLBHe8R
X+5REZlV/9chVyo6pZty6bZzyLpq8GfR6ibby6RxfBqC/hqFL9z9MwMnC9bxYcST
gbp26ckLyGP7YqEDd6FBa4N/VWh6V6762MDUI9j6nUltJ3Di6oqFq+lwAXowSK1q
PnX0c/v3NP/7w8DHtsr2DudTefHh4jHeNC9VvvdTS2IXmBKmDMWLhdl363pjy1l1
fWaGuyXTpwx/wcSSODAk5N7sdBFjoYnnEkxaj//8VPIlAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    from collections import defaultdict
    out = ["START"]
    try:
        from .fees import taker_fee_total, fee_per_contract
        f1 = lambda p: taker_fee_total(float(p), 1)
        f10 = lambda p: fee_per_contract(float(p), 10)
        rows = db.q("""SELECT price, fees, status, source, day, at, bought_at, sold_price, followed_pick
                       FROM bet_results WHERE contracts=1 AND price>0 AND price<1 AND fees>0""")
        tot = {"n": 0, "real": 0.0, "f1": 0.0, "f10": 0.0}
        cls = defaultdict(lambda: defaultdict(int))
        byday = defaultdict(lambda: [0, 0, 0, 0])   # n, below, equal, above
        sold = defaultdict(lambda: [0, 0, 0])
        for r in rows:
            fr = round(float(r["fees"]), 4); a = f1(r["price"])
            tot["n"] += 1; tot["real"] += fr; tot["f1"] += a; tot["f10"] += f10(r["price"])
            k = "below" if fr < a - 1e-9 else "equal" if abs(fr - a) < 1e-9 else "above"
            band = f"{int(float(r['price']) * 10) * 10}s"
            cls[band][k] += 1
            d = str(r["bought_at"] or r["at"] or r["day"] or "")[:10]
            b = byday[d]; b[0] += 1; b[{"below": 1, "equal": 2, "above": 3}[k]] += 1
            s = sold[str(r["status"])]; s[{"below": 0, "equal": 1, "above": 2}[k]] += 1
            # what a rounded-to-nearest-cent fee and an exact (unrounded) fee would be
        raw = sum(0.07 * float(r["price"]) * (1 - float(r["price"])) for r in rows)
        near = sum(round(0.07 * float(r["price"]) * (1 - float(r["price"])) + 1e-9, 2) for r in rows)
        out.append("TOT " + json.dumps(dict(tot, exact_unrounded=round(raw, 2), nearest_cent=round(near, 2))))
        out.append("BAND " + json.dumps({k: dict(v) for k, v in sorted(cls.items())}))
        out.append("STATUS " + json.dumps(dict(sold)))
        out.append("DAYS " + json.dumps(sorted(byday.items())))
        # rows below the round-up: does real == nearest cent?
        below = [r for r in rows if round(float(r["fees"]), 4) < f1(r["price"]) - 1e-9]
        nb = sum(abs(round(float(r["fees"]), 4) - round(0.07 * float(r["price"]) * (1 - float(r["price"])) + 1e-9, 2)) < 1e-9 for r in below)
        out.append("BELOW " + json.dumps({"n": len(below), "equal_nearest_cent": nb,
                   "examples": [[r["price"], r["fees"], r["status"], str(r["bought_at"] or r["at"] or "")[:16]] for r in below[:10]]}))
        above = [r for r in rows if round(float(r["fees"]), 4) > f1(r["price"]) + 1e-9]
        out.append("ABOVE " + json.dumps({"n": len(above), "examples": [[r["price"], r["fees"], r["status"], r["sold_price"]] for r in above[:10]]}))
        # rebounds Yes picks: price distribution and fee gap per share
        rb = db.q("""SELECT price FROM picks WHERE result IN ('won','lost') AND ticker LIKE 'KXNBAREB%' AND side='yes' AND price>0""")
        gap = sum(f1(r["price"]) - f10(r["price"]) for r in rb)
        out.append("REB " + json.dumps({"n": len(rb), "gap_total": round(gap, 2)}))
        cols = [r["name"] for r in db.q("PRAGMA table_info(bet_results)")]
        out.append("COLS " + json.dumps(cols))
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
