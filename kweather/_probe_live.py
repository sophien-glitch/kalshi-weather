"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoo6OF1BgYiM5wkxlJtW/
eKeV2GiIT1/Ejg1xZY2RfJnuEXQe8x2d5hBrTKU0kRf2Nl8E6YXgenWSNZc1tnLC
CM0RLxPQsFm6zBdegSxr110jkrpuj64p+dO0eo7QnQn6yAmYrK+/N0v2pH11WuGY
GfzYIvAFSeF/EYHpRPs5HFfgw+FalzNbP/Z1lF0+7l0dpNa/ylTTDsZWFp4OFLXc
DKKa9BbttnAIFpwa20AqvtAITR7l9h1VW1napL+NRVzffKitJinXSdWz9bSvtV31
zn5X0/DdZNSbU4XKFbL31xhNNj+r4KdtxsFTMYVE7bI/1ze2LZMX/qVDmhpdTRWm
goSMxL2UTcNMKyvUDb7oma2eIN4HKhW0UZyQoYX5a241nxe/THZG04JepzIhmoaI
Yj6cxTcdfZJgRtSPLykQWcNCkz3d5JJLjs+RLsiLKEX4mW7XPXlBchJ3Q0a7BgIT
9zhKxl4ySv4fXFTjCaZhHArQbmMw6GFvHS/W86bQe2inAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json
    from collections import Counter
    from . import started_keep as sk
    from . import learning as L
    out = []
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    pk = [r for r in db.q("SELECT * FROM picks WHERE market_date='2026-12-18' AND category IN ('props','sports')") if L.practice_reason(r, cfg) is None]
    out.append("BETNOW picks %d" % len(pk))
    agg = Counter()
    for r in pk[:60]:
        st = sk.start_of(r["ticker"], starts)
        evs = db.q("SELECT run_id, evaluated_at, flagged, skip_reason, price, ev_cents FROM evaluations WHERE ticker=? AND side=? ORDER BY evaluated_at", (r["ticker"], r["side"]))
        after = [e for e in evs if st and sk._when(e["evaluated_at"]) >= st]
        near = [e for e in evs if st and sk._when(e["evaluated_at"]) >= st - __import__("datetime").timedelta(minutes=12)]
        for e in near:
            agg[(e["skip_reason"] or "flagged/none")[:40], e["price"] is None, e["ev_cents"] is None] += 1
        if len(out) < 25:
            out.append("PK %s %s start=%s evs=%d near=%s" % (r["ticker"][-30:], r["side"], st.isoformat() if st else None, len(evs),
                       [(e["evaluated_at"][11:16], e["flagged"], (e["skip_reason"] or "")[:25], e["price"], None if e["ev_cents"] is None else round(e["ev_cents"], 1)) for e in near[:4]]))
    out.append("AGG " + json.dumps([[list(k), v] for k, v in agg.most_common(15)]))
    rs = db.q("SELECT skip_reason IS NULL a, price IS NULL b, ev_cents IS NULL c, category, COUNT(*) n FROM evaluations WHERE run_id=604 AND skip_reason=? GROUP BY 1,2,3,4", (sk.STARTED,))
    out.append("R604 " + json.dumps([dict(x) for x in rs]))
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
