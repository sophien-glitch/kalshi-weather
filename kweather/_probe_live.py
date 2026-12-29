"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA6vPVxOUZ43MwwzVBj1mJ
YT8+tconnLPBu83w2zHA/xq6HQNAik/o53eF/IIOaVHfWW3LOAqAtPVkb6LeQ59O
2GtgAn8qZmt4vcGS6zfG9DxEoVHbz3QF1MgeY4gnqNDBm+wy7Ci4Kv8sL/Mgf+d+
CZW3F6KLH7BceDSIz/1FqgSZ+DOxPQZh/KnghkZcx3Hpc+xrRMYFr7u60yUkTpO1
0sBX66EwHisTeKw+4C5W8iSLV7vvpAu8SqzxZo9+Xk4MWYL5JATzF5azmQsFwhUG
FAZRp5HPCwVzC0NBJX/btucWZj+1CeOQGzByiXnM4prSFaV0eRE1HarPEfJTg+Yx
HhDb43BwJUlF1qW9yFFdKFgzuWWO2u4GYQzmqqkYtRmSKtBliBXrUGkgzCNwY3M4
qx2D4vEVd5JmD+BScYXA9GtZFLE55uBxruH2Efe1hETM6o2rXVVQQvG/oeKFYEdj
C3BkwPAMpsIVrifKA96VUbTALXoaz1vQ+Ctb+wvw52zPAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        from . import reb_yes as R
        r = db.q("""SELECT MIN(market_date) a, MAX(market_date) b, COUNT(*) n FROM picks
                    WHERE category='props' AND side='yes' AND ticker LIKE ? AND price IS NOT NULL
                    AND price >= ? AND price < ? AND market_date >= ? AND result IN ('won','lost')""",
                    (R.SERIES + "-%", R.LO - 1e-9, R.HI - 1e-9, R.SINCE))[0]
        P("REB", dict(r), R.stats(db))
    except Exception:
        P("REBERR", traceback.format_exc()[-400:])
    try:
        from . import threes_one as T
        st = T.stats(db)
        rows = db.q("SELECT label, market_date, result FROM picks WHERE category='props' AND side='yes' AND ticker LIKE 'KXNBA3PT-%' AND market_date >= ? AND result IN ('won','lost')", (T.SINCE,))
        ds = sorted(r["market_date"] for r in rows if T.line_of(r["label"]) == 1)
        P("THREES", len(ds), ds[0] if ds else None, ds[-1] if ds else None, {k: st.get(k) for k in ("n", "won", "pnl", "open")})
    except Exception:
        P("THRERR", traceback.format_exc()[-400:])
    try:
        from . import split_tests as S
        from .closing import _eastern_date
        days = {}
        for r in db.q("SELECT * FROM picks WHERE category IN ('weather','props') AND created_at >= ?", (S.START,)):
            day = str(_eastern_date(r["created_at"]) or str(r["created_at"])[:10])
            if day < S.START or r["result"] not in ("won", "lost") or r["price"] is None:
                continue
            side = S.depth_side(r) or S.books_side(r, cfg)
            if side:
                days.setdefault(side, []).append((day, str(r["market_date"])))
        for k, v in days.items():
            P("SPLIT", k, len(v), "shown", min(x[0] for x in v), max(x[0] for x in v), "games", min(x[1] for x in v), max(x[1] for x in v))
        st = S.stats(db, cfg)
        P("SPLITSTATS", json.dumps({t: {s: {k: d[k] for k in ("n", "open")} for s, d in st[t]["new"].items()} for t in st}))
    except Exception:
        P("SPLITERR", traceback.format_exc()[-400:])
    try:
        from . import wx_practice as W
        st = W.stats(db, cfg)
        P("WX", st.get("first"), st.get("last"), st.get("days"), "picks", sum(g["n"] for g in st["groups"].values()),
          json.dumps({f"{k[0]}|{k[1]}": v["n"] for k, v in st["groups"].items()}))
    except Exception:
        P("WXERR", traceback.format_exc()[-400:])
    try:
        from . import combo_test as C
        st = C.stats(db)
        used, ds = {}, []
        for r in db.q("SELECT * FROM combo_test ORDER BY first_at, ticker"):
            if r["result"] not in ("won", "lost"):
                continue
            games = set(filter(None, (r["games"] or "").split(",")))
            day = used.setdefault(r["day"], set())
            if not games or games & day:
                continue
            day |= games
            ds.append(r["day"])
        P("COMBO", len(ds), min(ds), max(ds), {k: st["all"][k] for k in ("priced", "n")})
    except Exception:
        P("COMBOERR", traceback.format_exc()[-400:])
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
