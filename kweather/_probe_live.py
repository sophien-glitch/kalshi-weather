"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApWqsPsA9sSIdcySArZBR
i/UkICUun1ZbSHhnuX4p5/YvkJHZXzW9Jn+BqG9ki3W2Rv9KxoCeJ36n9WRN+b0T
iofJMAnIgIohPdgvSLpnfspM3KBpRljGreZsprTgyUevOr4S/kRN7fsRL8Y5gSCQ
DjqtUNIZAmCF6kpn7Ov5Y3W3TBW7MV/s2vQ4Hr3f0P6GMkkfcUQan9pCHks892IN
tGmqfE1D5DhSx70P4TjRTpVJxwBVCoqX1x/0P+ItYWUKZt0R5zVcLDyPQs1J/8Xf
e/DGjcRwafc82k01F+nDAFU5ghGnBqVXHBNWolwak2djkmPYh2nLZxNWy9VOOje+
M+CJkvexf+lHMoTaLZbGS9AqIgmPjPb+2uRuBUNCFIdmyd98Dj+12SPoMVVtWyre
/L7RDStvvcaF+aah7WsVmXfDOHgPktm7pKCs8MTF1w2YoCmd1yp0qbXv8Exs698A
lu1nVXg7A8DfPh9cAVvi7bQ0RIqUuq2Ad77zegpC5QeRAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict
    from .hourly_practice import favorite_result, band_of, settings as hs
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        hc = hs(cfg); over = int(hc.get("over_cents", 1))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in db.q("SELECT series, yes_price, result, close_time FROM hourly_practice"):
            if r["yes_price"] is None:
                continue
            side, won, pnl = favorite_result(r["yes_price"], r["result"], over, 0.07)
            fav = r["yes_price"] if side == "yes" else 1 - r["yes_price"]
            lo, hi = band_of(r["yes_price"])
            bnd = "%02d-%02d" % (round(lo * 100), round(min(hi, 1) * 100))
            day = str(r["close_time"])[:10]
            per = "last7" if day >= "2026-12-14" else "before"
            for k in (("ALL",), ("band", bnd), ("band", bnd, per), ("city", r["series"]), ("city", r["series"], bnd), ("per", per), ("day", day)):
                x = g[k]; x[0] += 1; x[1] += won; x[2] += fav; x[3] += pnl
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("HOURLY", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("H ERR", traceback.format_exc()[-600:])
    try:
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in db.q("SELECT * FROM picks WHERE category='weather' AND result IN ('won','lost') AND market_date >= '2026-11-30'"):
            win = r["result"] == "won"
            pnl = (1 - r["price"] if win else -r["price"]) - taker_fee_total(r["price"], 1, 0.07)
            ser = str(r["ticker"]).split("-")[0]
            for k in (("WX", "ALL"), ("WX", ser), ("WX", ser, r["side"]), ("WX", "city", r["city"] if "city" in r.keys() else "")):
                x = g[k]; x[0] += 1; x[1] += win; x[2] += r["price"]; x[3] += pnl
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("WXPICKS", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("W ERR", traceback.format_exc()[-600:])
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
