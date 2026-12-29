"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3a4SAmi62R10KoAb4XnX
X//v5K20574GCL/n1OqPzfBEZoHUWQlJFDLVOK2KpFOMYl9HE7o18Bd2N/FbFHQP
PQd8Vm9qF5H3y+6fEzwmy2SYrtbW4ZQDxC4RKi8iz5opoZZzUOQfVNN+el4oJ94j
5e8TLTVZJuGS55PSyVFUSr7dJUKxy7YBkLnDOQ72svzqI8HJJk7uT239nN3eYGDX
gyCeb+sNPXA4Xy6P9R9+VNkp5d3zC12yFGMzgnBP5TEExZDBX0Ok6QFwsmEoYssp
Cb44Ct+AQzaaWq857oT3vUg3OuwO5lAgfBwfkqpAgrztSPTTFDEmGU7+MlKTyMW5
xg+bepfZzk7qzmepW0R9Zr8jdIjGG+girVQPxnoJQ1673/lL3lUHLo88DANY9pVU
RHspNoYsia9bbvNtqTO8PhLIKk8IZClPL7fVsn7eczU6WbVf/j3EcJ8J+OLAt9mV
LB/ASHJ/h9N74fTloFz3NNMtc9WpxD7bNxf+7oFnxCW/AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    for t in ("poly_check", "waiting_practice", "waiting_orders", "src_check", "ingame_snaps", "sure5_practice", "hourly_practice", "tennis_trials", "safer_practice", "game_line_picks", "combo_legs"):
        try:
            cols = [r["name"] for r in db.q(f"PRAGMA table_info({t})")]
            P("COLS", t, cols)
            dcs = [c for c in cols if any(k in c for k in ("date", "day", "_at", "logged"))]
            for c in dcs[:4]:
                r = db.q(f"SELECT MIN({c}) a, MAX({c}) b, COUNT({c}) n FROM {t}")[0]
                P("SPAN", t, c, dict(r))
            rc = next((c for c in ("result", "won", "outcome", "graded", "pnl") if c in cols), None)
            if rc:
                P("GRADED", t, rc, db.q(f"SELECT COUNT(*) n FROM {t} WHERE {rc} IS NOT NULL")[0]["n"])
        except Exception:
            P("ERR", t, traceback.format_exc()[-300:])
    try:
        rows = db.q("SELECT * FROM combo_legs WHERE combo_ticker LIKE 'KXMVECROSSCATEGORY-S2026BPDSZRBPK7JIDY4V%' OR ticker LIKE 'KXMVECROSSCATEGORY-S2026BPDSZRBPK7JIDY4V%'")
        P("LEGS", json.dumps([dict(r) for r in rows]))
    except Exception:
        P("LEGERR", traceback.format_exc()[-300:])
    try:
        from .digest import _game_day
        n = p = 0
        for r in db.q("SELECT * FROM bet_results WHERE kind='combo' AND status IN ('won','lost','sold') AND at IS NOT NULL"):
            h = int(r["at"][11:13])
            if 5 <= h < 10:
                n += 1; p += r["pnl"] or 0
        P("COMBO_AFTER_MIDNIGHT", n, round(p, 2))
    except Exception:
        P("CERR", traceback.format_exc()[-300:])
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
