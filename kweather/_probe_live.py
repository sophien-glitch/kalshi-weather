"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAqqHOG67M3orZC301IOhN
SkXmJO7hFLTANQYHVXx6rpxd1v4bdje/m3sDW+vorCsC36otzRUbxTna9vNsCNrr
QccTOyLfJGAz2Ks0khU1mJR65AzDejSr3vGTkD63M4vRrNaWHFrgl0GMSZs0Qr9c
UbZfZ1XqflzB08O6xrVhHSsg0XS1KOcha+MgHBzWkDCb9gW7tOK4lz91cQw8LO1O
NDK7EXgdhkoTZb7eqzcNVDA7aBociJKMK3WgYLEctl5BUkN1gdIm2Za27E21Z2i6
pHm1Kto39U9ONITvwpN9PO2PnRBQFlSaofFy6xcWoIZXbkJKpESwjA3GfNSnpkjx
3okt/zHMfFlS+nxweLVSRdY+nF+HfW2J+Yy5OlOBLWGTHfkaLkLpoYM+KL1tQc0K
5Wq37Wr44mDePOvINpf199koc8Quf7LAUTwlrFKVvD4rutGsfC5zghUuc3OcnLZo
31tOCLLtdamh9yHaf8DMtfMc6bb3J4RMWEUr48GE+eIDAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        rows = [r for r in db.q("SELECT * FROM bet_results") if r["status"] == "open"]
        bd = defaultdict(int)
        for r in rows:
            bd[_game_day(r)] += 1
        P("OPEN by day", dict(sorted(bd.items())))
        for r in sorted(rows, key=lambda r: str(r["at"])):
            P("OPEN", _game_day(r), str(r["at"])[:16], str(r["ticker"])[:45], (r["label"] or "")[:40], r["side"], r["contracts"], "bid=%s" % (r["bid_now"] if "bid_now" in r.keys() else ""), "app" if r["followed_pick"] else "own")
        t = [r["ticker"] for r in rows]
        st = db.q("SELECT ticker, result FROM settlements WHERE ticker IN (%s)" % ",".join("?" * len(t)), t) if t else []
        P("MARKET SETTLED in app db", len(st), [(s["ticker"][:40], s["result"]) for s in st][:30])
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
