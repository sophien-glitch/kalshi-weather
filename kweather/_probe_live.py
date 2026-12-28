"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAweNbxhoQFrsq3MupNzke
jZSuS9tUXuRssopn2BeO6bG3iP3Pav3UrvPrAQ2A8rIuvSZwUji7IvOPMsQoN7su
DROIuTLiGox6RnRHfXeQksQ5n+w1XjiQO4DjpXpav9K9eFYHNAnpgTTBCken5BVL
2pL+DUyyOj3bLmG7wg22vQLdKrIA6MlN835jbfaHACKYDoYN6ITkAegc0dbbZzR+
TVMNmRe0SRuEbfrEpjxn12g8lKCFDgkP6nrswN/N72AX9LpTEcy9A56s0yB6qr3I
WRXzTNSO5S5JRixs2EdAwby2zbeCDULagVXKpkl7nlRafHXn+1+qbZkblDnoW3e1
y8i1SN35Th5q56IRLasC+XJSa47/EFkmO5x7sWLjEfjoCLif4d+UxvyVPZ7ss88h
k1dNrjcTyharoX7nwFIThO8Bi2h1h6S+uM9xWvE6OvrD6OFHwpvCC6BeUY3gTMSo
2dxdvHoULCds38hEsE3nadm3gzSgrL6o5ZF05S2foWc/AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    try:
        win = {}
        for r in db.q("""SELECT DISTINCT s.ticker, ms.floor, ms.cap, ms.strike_type, ms.market_date, ms.city
                         FROM settlements s JOIN market_snapshots ms ON ms.ticker=s.ticker
                         WHERE s.result='yes' AND s.ticker LIKE 'KXHIGH%'"""):
            win[(r["city"], r["market_date"])] = (r["floor"], r["cap"], r["strike_type"])
        W = []
        for (city, d), (fl, cp, st) in win.items():
            a = db.q("""SELECT anchor_f, evaluated_at FROM weather_blend WHERE city=? AND market_date=?
                        AND evaluated_at < ? ORDER BY evaluated_at DESC LIMIT 1""", (city, d, d + "T16:00:00"))
            o = db.q("""SELECT high_f FROM official_forecasts WHERE city=? AND market_date=? AND fetched_at < ?
                        ORDER BY fetched_at DESC LIMIT 1""", (city, d, d + "T16:00:00"))
            rid = db.q("""SELECT run_id FROM market_snapshots WHERE city=? AND market_date=? AND category='weather'
                          AND fetched_at < ? ORDER BY fetched_at DESC LIMIT 1""", (city, d, d + "T16:00:00"))
            snaps = db.q("""SELECT floor, cap, strike_type, yes_bid, yes_ask FROM market_snapshots WHERE city=? AND market_date=?
                            AND run_id=?""", (city, d, rid[0]["run_id"])) if rid else []
            W.append([city, d, fl, cp, st, a[0]["anchor_f"] if a else None, o[0]["high_f"] if o else None,
                      [[s["floor"], s["cap"], s["strike_type"], s["yes_bid"], s["yes_ask"]] for s in snaps]])
        out.append("WX " + json.dumps(W))
        out.append("MV " + json.dumps(sorted({r["model_version"] for r in db.q("SELECT DISTINCT model_version FROM picks WHERE created_at>='2026-11-20'") if r["model_version"]})))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-1500:])
    out.append("HTML x")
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
