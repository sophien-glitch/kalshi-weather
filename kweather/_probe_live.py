"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAv5pNtIUP7tYRGl0k39PH
ZAbbChtgqzGcs/vhLMKvU/JSiSE1Z/DKvqYStUBexUzZZmIucBrVByeDzRLEjKV7
MqD/GM80wGgH/FlpbtKu4AcUvbYF+++I+QCbz/QTjBDN6Kqhg/IZyENgwJHF5nSb
Zc6JjmIOe/3BKcGWDCV6USZtjO4VApCviX4qPC3wWD/U/SThh3okBrWDcrqrUd0D
XZmNYDuoCyrrmTbcDyLlMlfBxgqx68gm4COyTQpU1nx99rbMxTAzw/Qk+1VgQrXu
orUtp8016l+au+xHEHVBrADaX2boLAD8Erj10KyfDFzeFHcTY4WYTpXGXcivJyMC
L0Jb5pc1hULGvSdp7j4l9whF+MLflxUmamPh+yEWAuOusTYUzdMgNP6LHu3PkBEW
VaeCW7AgSypz52lZwlwWFuEPmLOG1yo4kM4CmYxnYK+JjDyGRmxm7qN2N6Q0S2Sq
IPI+k05yJC6OMAopk3UnkqlYF/2NFgooq5PsZL601DeLAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from .learning import practice_reason, health_kind, kind_name
    out = []
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        try:
            from .home_away import where
        except Exception:
            where = lambda t: None
        rows = db.q("SELECT * FROM picks WHERE market_date >= '2026-11-20' AND result IN ('won','lost')")
        for r in rows:
            d = dict(r)
            try:
                grp = practice_reason(r, cfg) or "BETNOW"
            except Exception:
                grp = "ERR"
            try:
                wh = where(d["ticker"]) if d["category"] == "props" else None
            except Exception:
                wh = None
            keep = {k: d.get(k) for k in ("id", "created_at", "market_date", "category", "ticker", "side", "price", "fee",
                                         "prob", "ev_cents", "result", "contracts_available", "practice_price",
                                         "practice_at", "betnow_at", "tier")}
            keep["reason"] = (d.get("reason") or "")[:260]
            keep["grp"] = grp
            keep["kind"] = kind_name(health_kind(r))
            keep["where"] = wh
            keep["start"] = starts.get(d["ticker"])
            out.append(json.dumps(keep, default=str, separators=(",", ":")))
        out.append("COUNT %d" % len(rows))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-1500:])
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
