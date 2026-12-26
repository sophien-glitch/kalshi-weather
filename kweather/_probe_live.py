"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA5gWRWIeFGAi5Uq9L8nEo
//APz58Si3Y1WoTruvUlwm1GS72Wpkf5rA8PgsTLrI6ZW4kxSmMycyomeWDBAeh0
rcS02+eaa6iKfTXRdTelHbx3XvCa9+wLHa+JKQAwlQCNsfmnWpfQI8ItY4gEzz7m
wMGGSd0dTNKc8xWr3G6eXUEhxdt6RLPVQByPuQBE78AiPfmsfjiljY+4KiBYsJHK
WVSZDdxish70m/L3uWg+Mt+pRCjNN3bvjuskZRZhrqqLUVzCRPyKDCL+6gybGRMs
bSYtVoOS55DYvX82KaMXoJASrZMLM92UF1zabikPlFzk22viKlkMKFw9UkS+ci1V
bw2mKJtJ3k3pHc4BuCWUza+2e3mHJ1Ps4tluSvF8YAUdT0Km2NUILlY5ThZQacbW
mwYlAbrseaZtAKwzAlCLfMu9IJYiDus7VQrlPywJDE5qgZFTnALChTkHnllIuPsS
Qv5yO4NfauRNQZXzd1jJSI01wlc7Njlund6aFKrGHQwzAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, json, traceback, unicodedata
    from datetime import timezone, timedelta
    from . import closing, digest
    from .http import Http
    from .sources.kalshi import KalshiClient, parse_market
    from .learning import practice_reason
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    CT = timezone(timedelta(hours=-6))
    def ct(t):
        return t.astimezone(CT).strftime("%I:%M %p").lstrip("0") if t else "?"
    try:
        k = KalshiClient(Http("kweather-probe"), cfg["kalshi"]["base_urls"])
    except Exception as e:
        k = None; P("KERR", e)
    def live(t):
        try:
            return parse_market(k.market(t)) if k else None
        except Exception as e:
            return {"err": str(e)[:60]}
    try:
        P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
        for r in db.q("SELECT * FROM bet_results WHERE status='open'"):
            m = live(r["ticker"]) or {}
            st = closing.game_start(r["ticker"])
            P("BET", (r["label"] or "")[:70], "| side", r["side"], "| shares", r["contracts"], "| paid", r["price"], "fees", r["fees"], "| bid_now", r["bid_now"],
              "| live yes bid/ask", m.get("yes_bid"), m.get("yes_ask"), m.get("status"), "| app" if r["followed_pick"] else "| own", "| bought", str(r["at"])[:16], "| start CT", ct(st))
            for l in (m.get("legs") or []):
                lm = live(l["market_ticker"]) or {}
                ls = closing.game_start(l["market_ticker"])
                P("  LEG", l["side"], lm.get("label") or lm.get("title") or l["market_ticker"], "| ticker", l["market_ticker"][:45], "| status", lm.get("status"), "| result", lm.get("result"),
                  "| yes bid/ask", lm.get("yes_bid"), lm.get("yes_ask"), "| start CT", ct(ls))
    except Exception:
        P("A ERR", traceback.format_exc()[-800:])
    try:
        rid = db.q("SELECT MAX(run_id) r FROM evaluations")[0]["r"]
        rows = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=2 ORDER BY prob DESC, ev_cents DESC", (rid,))
        allrows, more = digest.cap_likely(rows, cfg, digest.my_positions(db), 500)
        P("CAP", len(rows), "bettable", more + 500 if more else len(allrows))
        bet = [n for n in allrows if not digest._have(digest.my_positions(db), n)]
        for i, n in enumerate(bet):
            st = closing.game_start(n["ticker"])
            P("LIKELY", i + 1, (n["label"] or "")[:70], "|", n["side"], "| price", n["price"], "| app", round(n["prob"] or 0, 2), "| ev", round(n["ev_cents"] or 0, 1), "| start CT", ct(st), "| game", (n["ticker"] or "").split("-")[1] if "-" in (n["ticker"] or "") else "")
        P("FLAG1", [((n["label"] or "")[:60], n["side"], n["price"]) for n in db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=1", (rid,)) if practice_reason(n, cfg) is None])
    except Exception:
        P("B ERR", traceback.format_exc()[-800:])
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
