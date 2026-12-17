"""TEMP probe (deleted after): Dec 17 night review. Output is encrypted with a one-time public
key, so only ciphertext reaches the public log."""
import base64, json
from collections import defaultdict

PUB = open(__file__.replace("_probe_night.py", "_probe_night.pub"), "rb").read()


def _s(f):
    try:
        return f()
    except Exception as e:
        return "ERR " + str(e)[:200]


def run(db, cfg):
    from datetime import datetime, timezone
    from . import learning as L
    from .new_sources import ticker_day
    from .http import Http
    from .sources.kalshi import KalshiClient
    from .sources import espn
    from . import gameday as G
    from .closing import odds_age_hours
    res = {}
    rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND ticker LIKE 'KXNBAPTS%'")
    out = []
    for r in rows:
        out.append({"t": r["ticker"], "s": r["side"], "p": r["price"], "f": r["fee"], "r": r["result"], "pr": r["prob"],
                    "md": r["market_date"], "c": r["created_at"], "o": r["odds_at"], "tier": r["tier"],
                    "why": _s(lambda: L.practice_reason(r, cfg)), "k": _s(lambda: L.health_kind(r))})
    res["pts"] = out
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
