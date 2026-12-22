"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxRPl4fa5hJWBpiYDyQPf
zelOaYdcgI5kwRaZ5i7o5593zCTFxhWhx+AqJy1amlkS2+SHxFKfOxNDLYYyYjsE
3jcurM0cRqbZjUJLVH2ZxpbMX4nhcC6VIbK7033wFBiF3RBvSlOEX1p4DGuxgFAl
pB4YoLKobZaDjWB9XA9KoWQyLng24mEIfFFM/Pa+BsEe0ALo72Ysk4a4sGnzlkMB
UDvWkBcvP3i+fAnCPZv0orwrV+7lm4wh0tMw6HHagdlHgbCk8a5pOaHJ6RIYYnYp
7BvyKbJO626Mp+TMTXsioJ32J7zMmbegD6GqezY3w3Y23Loio3wppPrquJrxmlxV
C3PWHlfqk7buJK1nWGb2fb4eu7jnWxm1t+E5GoIkcfCx0Unw8mwrxlNc7WryV9av
AOLq7mFT4+nHAReRxDGC4WtF+gf8jsUEysV+/QHLpE4a3MOSz0wU+EnhBrb8tkG+
MafFvQmdxbwMZjy3a3gUfnCM65KUTdKQHTdnxIYeuygdAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict
    from datetime import datetime, timedelta
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    try:
        rows = db.q("SELECT * FROM bet_results")
        st = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            if r["status"] not in ("won", "lost", "sold"):
                continue
            gd = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            for k in (("all",), (who,), (gd, "all"), (gd, who)):
                if len(k) == 2 and k[0] < "2026-12-21":
                    continue
                x = st[k]; x[0] += 1; x[1] += r["status"] == "won"; x[2] += r["pnl"] or 0
            if gd >= "2026-12-22":
                P("BET22", who, r["status"], (r["label"] or "")[:60], r["side"], r["price"], r["contracts"], r["pnl"])
        for k, x in sorted(st.items(), key=lambda kv: str(kv[0])):
            P("SUM", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
        op = [r for r in rows if r["status"] not in ("won", "lost", "sold") and _game_day(r) >= "2026-12-21"]
        for r in op:
            P("OPEN", _game_day(r), r["status"], (r["label"] or "")[:60], r["side"], r["price"], r["contracts"])
    except Exception:
        P("A ERR", traceback.format_exc()[-500:])
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date='2026-12-21'")
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in prs:
            bn = practice_reason(r, cfg) is None
            if r["result"] not in ("won", "lost"):
                P("WAITPICK", "BETNOW" if bn else "PRAC", (r["label"] or "")[:60], r["result"], r["checked_at"] if "checked_at" in r.keys() else "")
                continue
            win = r["result"] == "won"
            for k in (("BETNOW" if bn else "PRAC", "ALL"),):
                x = g[k]; x[0] += 1; x[1] += win; x[2] += r["price"]; x[3] += pnl1(r["price"], win)
        for k, x in g.items():
            P("PRAC21", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("B ERR", traceback.format_exc()[-500:])
    try:
        run = db.q("SELECT * FROM runs WHERE kind='update' ORDER BY id DESC LIMIT 1")[0]
        P("RUN", run["id"], run["started_at"])
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        fl = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged IN (1,2)", (run["id"],))
        t0 = datetime.fromisoformat(run["started_at"].replace("Z", "+00:00"))
        bn = [r for r in fl if practice_reason(r, cfg) is None]
        late = [r for r in bn if starts.get(r["ticker"]) and datetime.fromisoformat(starts[r["ticker"]].replace("Z", "+00:00")) < t0 - timedelta(minutes=30)]
        old = []
        for r in bn:
            oa = r["odds_at"] if "odds_at" in r.keys() else None
            if oa and str(r["ticker"]).startswith("KXNBA") and r["category"] == "props":
                if datetime.fromisoformat(str(oa).replace("Z", "+00:00")) < t0 - timedelta(hours=3):
                    old.append(r)
        P("FLAGCHECK flagged=%d betnow=%d late30=%d oldodds=%d" % (len(fl), len(bn), len(late), len(old)))
    except Exception:
        P("C ERR", traceback.format_exc()[-500:])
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
