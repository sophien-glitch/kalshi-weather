"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyiAR76URRBwrlckz+POO
bUcNPjTTvAffdXrmn+LKnPNzp6DFxkMJnhROSccNgjht8VRZ/Hlngv4VsxhuIrHp
r2NNJ8fCUDXMSc9RX9wNUZRmOeyyt/UzV32XYWlfLnUN76kwsruM26iC7famULRC
lgW+TWS8t9UVjmgBAX9xdOaz4eZhqK/c1JPh/qFRI+NCBpoMgz9d2Lg3E4yxjrcW
JGrsysGCOCgUDlMftMNZm9RXIiMQbq0IEI31jPPLlTGJzMOJ51BRN54NtUc9fKlF
liyqvqnsAWs1YKR9Ujw55igJlrx5zCAfdkSbTkM1LjUOOkwmTjeWcl31SKPCg3Lh
olHCGRTZkurU6U13MggzTnpQ5ilqVa2z//1l55rs8VE3jR4W+n6dty1X0qy7hok3
xCKbFOJfQh7RyupWlDA3nNRnzRSCBth/iSBv3h62jEqw9EPquMQQTrbR1b8IPf1V
pn22TfawwqOzWBUmxFENMcaQY20uWEHVEdSbT5hN2icXAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, traceback
    from datetime import datetime, timezone
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    def ts(s):
        try: t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception: return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        i = h.find("Ideas being tested</div>"); j = h.find("Experiments</b>", i)
        t = page_check.page_text(h[i:j if j > 0 else i + 300000])
        for key in ("Polymarket second opinion", "Polymarket", "Kalshi combos", "combo", "4+ sportsbooks", "sportsbooks"):
            for m in re.finditer(re.escape(key), t):
                P("T", key, "@%d" % m.start(), t[max(0, m.start() - 100):m.start() + 1400])
                break
        k = h.find("id='record'")
        t2 = page_check.page_text(h[k:k + 400000])
        for key in ("Buy now vs", "buy now", "Verdict Jan 17", "Jan 14", "Jan 8"):
            m = re.search(re.escape(key), t2)
            if m: P("R", key, t2[max(0, m.start() - 300):m.start() + 1200])
    except Exception:
        P("ERR4", traceback.format_exc()[-800:])
    try:
        from .betnow import max_price_cents
        from .learning import practice_reason
        starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
        cross = []; nbn = 0
        for p in db.q("SELECT * FROM picks WHERE rule_set IS NOT NULL AND category IN ('props','sports','combo')"):
            try:
                if practice_reason(p, cfg) is not None or p["prob"] is None: continue
                mx = max_price_cents(float(p["prob"]), cfg)
            except Exception:
                continue
            if mx is None: continue
            nbn += 1
            s0 = starts.get(p["ticker"])
            evs = db.q("SELECT evaluated_at, price FROM evaluations WHERE ticker=? AND side=? AND evaluated_at >= ? ORDER BY run_id", (p["ticker"], p["side"], str(p["created_at"])))
            pre = [e for e in evs if s0 and ts(e["evaluated_at"]) and ts(e["evaluated_at"]) < s0]
            over = [e for e in pre if e["price"] and round(float(e["price"]) * 100) > mx]
            if over: cross.append(((p["label"] or "")[:45], "max", mx, "first", round(float(p["price"]) * 100), [round(float(e["price"]) * 100) for e in over][:4], str(over[0]["evaluated_at"])[5:16], "start", str(s0)[5:16]))
        P("PRECROSS tagged_betnow=%d crossed_before_start=%d" % (nbn, len(cross)))
        for c in cross[:25]: P("PC", json.dumps(c))
    except Exception:
        P("ERR2", traceback.format_exc()[-800:])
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
