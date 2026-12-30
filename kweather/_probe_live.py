"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAmrEWpz/phSV8SXMso+qu
zxMLxZ0mgFvz5KoCdkyg+RpiVoPxcyOGKMN5TGkIKNy8vc1GRdFCC2ZJ3IrmrQYf
n5LBwTVU1ZN6bBCbYC90IT5NGcnaGuRo+aBMVF4nzqnwlpGOj9s8TOu/p/EkioIQ
ZSAP8Laiat7lKgRmT3sItovhMFYFEbRXX5zVfCWXm4ekYoc83/FTCiexCv0NtT85
VCUEiI92WL5qujV6Y4XLdKMlc3bw/Bs1ea7KLHspQFeb93b532/AUlbEqyU5GCMs
fatmYD3WlK24lQQWvo9Ra5XJGGVvXNdDdTtM6N0Uh7UuZmqVlZbS0S3vFju58WkG
YWAydtebzxkxsq1rpNhZex1bVN2ig3QzgGe4fEcZjEGpJzsuZF8I+VqX5dOLwfJk
8O9u9Ypxo9G7ve51mvuEB5xxc0RARrNe7+LMHR8JDuN11K8yKF7WQe2Pz6El6nHE
NRoPe8pT66kbk2wHtb/mfcGv+bUqjqODxyWGuv9KCuxNAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback
    from datetime import datetime
    from .learning import practice_reason
    from .counting import on_bet_now_at, _pnl, _t
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        for t in ("KXNBAREB-26DEC29BKNPOR-BKNJRANDLE30-4", "KXNBAREB-26DEC29HOULAL-HOUATHOMPSON1-4"):
            for p in db.q("SELECT id, price, practice_price, practice_at, created_at, betnow_at, tier, rule_set, result, pnl_dollars, stake FROM picks WHERE ticker=?", (t,)):
                P("PICK", t, json.dumps(dict(p)))
            P("EXEC", t, json.dumps([dict(r) for r in db.q("SELECT * FROM exec_test WHERE ticker=?", (t,))]) if "ticker" in [c["name"] for c in db.q("PRAGMA table_info(exec_test)")] else "no ticker col")
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        rows = [dict(r) for r in db.q("SELECT * FROM picks WHERE market_date >= '2026-11-20' AND price IS NOT NULL AND category IN ('props','sports')")]
        hit = []
        nprac = 0
        for r in rows:
            o = dict(r)
            if r["betnow_at"]:
                o["price"] = r["practice_price"]; o["created_at"] = r["practice_at"] or r["created_at"]
            try:
                if practice_reason(o, cfg) is None:
                    continue
            except Exception:
                continue
            nprac += 1
            st = starts.get(r["ticker"])
            evs = db.q("""SELECT evaluated_at, odds_at, price, fee, prob, ev_cents, flagged FROM evaluations
                          WHERE ticker=? AND side=? AND flagged IN (1,2) AND price > 0 AND evaluated_at >= ? ORDER BY evaluated_at""",
                       (r["ticker"], r["side"], o["created_at"] or ""))
            first = None
            for e in evs:
                if st and _t(e["evaluated_at"]) >= _t(st):
                    break
                if on_bet_now_at(o, dict(e), cfg):
                    first = dict(e); break
            if first and first["flagged"] == 2 and (not r["betnow_at"] or first["evaluated_at"] < r["betnow_at"]):
                newp = _pnl(o, first["price"], cfg) if r["result"] in ("won", "lost") else None
                hit.append({"label": (r["label"] or "")[:45], "md": r["market_date"], "res": r["result"], "now_price": r["price"], "now_at": r["betnow_at"],
                            "should_price": first["price"], "should_at": first["evaluated_at"], "pnl_now": r["pnl_dollars"], "pnl_should": newp, "stake": r["stake"], "tag": r["rule_set"]})
        P("PRACROWS", nprac)
        P("HITS", len(hit), "moved_already", sum(1 for h in hit if h["now_at"]), "finished", sum(1 for h in hit if h["res"] in ("won","lost")))
        dif = [((h["pnl_should"] or 0) - (h["pnl_now"] or 0)) / (h["stake"] or 1) for h in hit if h["res"] in ("won", "lost")]
        P("DIFF_1share", round(sum(dif), 2), "dates", min([h["md"] for h in hit] or [None]), max([h["md"] for h in hit] or [None]))
        P("HITLIST", json.dumps(hit[:12]))
        P("TAGGEDHITS", sum(1 for h in hit if h["tag"]))
    except Exception:
        P("B ERR", traceback.format_exc()[-700:])
    try:
        import os
        from . import digest, page_check
        p = "/tmp/pgy.html"; digest.write_digest(db, cfg, p); h = open(p).read()
        i = h.find("Could a practice-only kind come back?"); j = h.find("Ideas being tested</div>", i)
        P("COMEBACK", page_check.page_text(h[i:j]))
        i = h.find("<section id='record'>"); 
        P("RECTOP", page_check.page_text(h[i:h.find("Could a practice-only kind come back?", i)])[:9000])
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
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
