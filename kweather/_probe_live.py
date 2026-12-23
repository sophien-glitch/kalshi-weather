"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArKUx4P3GrFiIfJgpwH08
70h4BxlaBJNUOdYk/otCBtVUJMPK7G7oPoOrYUQkP9xCC//XVXzQSPmG8BrbTRFF
wnp4EeBVzlXLH5LrsYbvNCSNmCO5r5u7dkxVKITP7DA2TX64a/sxdDxBfPcHNuMM
6WQk9+RI89h/CXS9PQUFyWjUw3JekfqaFXQXiQYw8HIDrpH912r71o+WnCBW+PG2
86+3eCTQirNC0dc5eaohU3u7te5L6bPldzXqJ/Ppcei/dMTZDXpL7E+/JxmQDEhn
WbYPue0R2JTQsB8Jq0Oq6NlfihmJz3W3kA3kxJxF5W/scVKPbc54hA6zU/W5+sVT
Sc1EHWDaI8BlPo+OUPWYCxAT8H45rAvOHrAYFrb5/pjozcYRTJdz7kADAj1QhCfr
nkjOi5fUebkVBYcM0BpyS4BZVSL1InwVhfTcKwbTW5m05/XTjGG8uuJyAvKmyefq
9IziiYgpLjcF/0bRNagtv7xQKARrkc4q+/iJxt/MpUqbAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import copy, json, traceback
    from collections import defaultdict
    from datetime import datetime, timezone
    from .early_late import stats, _t
    from .learning import practice_reason
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        P("TODAY", json.dumps(stats(db, cfg)))
        c2 = copy.deepcopy(cfg)
        po = c2["picks"]["practice_only"]
        po["no_series"] = [s for s in po["no_series"] if s != "KXNBA3PT"]
        P("WITH_THREES_NO", json.dumps(stats(db, c2)))
        # same, only picks for games up to Dec 21 (what Monday's 1:16 AM page could count)
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in db.q("SELECT * FROM picks WHERE category='props' AND market_date >= '2026-11-30'"):
            r = dict(r)
            st = starts.get(r["ticker"])
            if not st or not r.get("created_at") or r["result"] not in ("won", "lost"):
                continue
            h = (_t(st) - _t(r["created_at"])).total_seconds() / 3600
            if h < 3:
                continue
            why_now = practice_reason(r, cfg)
            why_old = practice_reason(r, c2)
            md = str(r["market_date"])[:10]
            tag = ("in_both" if not why_now and not why_old else "dropped_by_threes_move" if why_now and not why_old
                   else "new_since" if not why_now else "neither")
            per = "to_dec21" if md <= "2026-12-21" else "dec22+"
            x = g[(tag, per)]; x[0] += 1; x[1] += r["result"] == "won"; x[2] += (r["pnl_dollars"] or 0) / (r["stake"] or 1)
        for k, x in sorted(g.items()):
            P("SPLIT", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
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
