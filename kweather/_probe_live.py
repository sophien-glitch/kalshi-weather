"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwM040R9tR6xqWMgvLsT7
7xfccVaHWvh9vP04ou82uvdIhvc4uN7BmOliwag6RbtVseUH61tMgDlRqY8MvbXS
rfSSOI9rERt3rc3DQ+LNN/RlTCf0a/j5EOPucgpTtFLcMs0O3C+vuxFhXE5o59et
rQtZCDs+eMNGKsK4aTU55MpmeFaFzRAuWSgLgK0lGJA91T/CkmD0qtf4wE7lnSRw
pvQhgNeo87VIWAMpBxY8uzdfNMqgthTL0LVVZ8+Y75HRnoLbscxs7L971ttg/Z5c
ZdSzHJ403+OFWjtw6CIKRvNIMl0Hphkw1hEsAxLgqZd8P3uzUyhDbN5wICMfLoKD
f6oHzTu+9Du9cDhxZMCqSG0b5FnrimGio6W7z1QNtwGJbPNDqGp/lHijKxq9g/u0
fattbkeooiaYtMR12ELiova0a1h0jgXmjLnmcajqOokIA8lG4vhKN5k2BSuFzCNc
SRLAAA2rt7PKR5os0T9226WXc9ph2KhOAOihDdLGnjIBAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback
    from . import closing
    from .digest import is_hidden
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-27T11:00' ORDER BY id")
        for r in runs:
            ev = db.q("SELECT ticker, side, flagged, prob, price, reason, tier FROM evaluations WHERE run_id=? AND flagged=1", (r["id"],))
            full = []
            for e in ev:
                try:
                    if is_hidden(e, cfg) or closing.practice_only(e, cfg):
                        continue
                except Exception:
                    continue
                full.append(e["ticker"].split("-")[-2][-14:] + "-" + e["ticker"].split("-")[-1] + ":" + e["side"])
            if full:
                P("RUN", r["started_at"][:16], len(full), full[:6])
        last = db.q("SELECT id, started_at FROM runs WHERE started_at <= '2026-12-31T17:20' ORDER BY id DESC LIMIT 1")[0]
        for t in ("SASDHARPER2-10", "ORLABLACK0-2", "INDIZUBAC40-6", "ORLWCARTER34-4", "ORLNVUCEVIC9-4", "MINADOSUNMU13-2", "DENJMURRAY27-2", "BKNMBROWN0-10", "BKNJRANDLE30-4"):
            e = db.q("SELECT ticker, flagged, prob, price, ev_cents, substr(reason,1,50) r FROM evaluations WHERE run_id=? AND ticker LIKE ?", (last["id"], "%" + t))
            P("CARD", last["started_at"][:16], t, json.dumps([dict(x) for x in e]))
        p = db.q("SELECT ticker, tier, rule_set, created_at, betnow_at FROM picks WHERE market_date='2026-12-31' AND tier='edge'")
        P("EDGEPICKS", json.dumps([dict(x) for x in p]))
        ex = db.q("SELECT ticker, kind, enrolled_at FROM exec_test WHERE enrolled_at >= '2026-12-31T11:00'")
        P("EXEC", json.dumps([dict(x) for x in ex]))
    except Exception:
        P("ERR", traceback.format_exc()[-700:])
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
