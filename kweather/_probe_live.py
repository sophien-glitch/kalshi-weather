"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAmcHrdwWH1lJCDmEdeNmz
sFfCEMr3m72mifhFOcnaD+3AAZUKdNG/i5U2C2IkyBLWuwRvTK0zyl7/omstGEKR
Fc1w9eDaJTWaNXY6e+Rtxbaj0d0jZnR+niS8We6EfDECTj6QYH8fdEjGZctZd1nn
Nwyv6W7S3cI5FSJED1kkNlbyTLn4bSZe5rXCQCjRoDsd8RyCjauRFR7Nl7tK4HzS
mvlpRPM9JT5XxZ1n6FP1IdRiE+8NUsVbUOhF8iMW1zARs06KvbQjYzHi9K7apY+g
VHYzJMxHQQ0NONCdCvNqH/COX3RJeVF3dTOVE3z/4QOCumU0vwe7Jt5v+a+X0zLi
Rt7I11HZJAeKW2Jp2ApuFgeBcwgr/XPQ+0nkfbaJY1UueCDPlKt5nOAqJSgfv/cn
MxJNpoVnS8PoCzHvmUL+XuBRAQBOJZ1XKZdxVQqyqS3kEeR3xaI3k6dL49qMgLj4
EMNAItvTe3+eERAnCgi90wvJ8jOUT38maAsAuiVMvTobAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, re, traceback
    from collections import defaultdict
    from datetime import date
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    from .digest import _game_day, write_digest
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-21"
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    # A. page text: Reflect and Record, exactly as the page shows them
    g = None
    try:
        import os
        os.makedirs("/tmp/pgx", exist_ok=True)
        _, g = write_digest(db, cfg, "/tmp/pgx/today.html")
        html = open("/tmp/pgx/today.html").read()
        def txt(sec):
            m = re.search(r"<section id='%s'.*?</section>" % sec, html, re.S)
            if not m:
                return "(no section %s)" % sec
            t = m.group(0)
            t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S)
            t = re.sub(r"</(p|div|tr|li|h2|h3|h4|summary|section|table)>|<br\s*/?>", "\n", t)
            t = re.sub(r"<(td|th)[^>]*>", " | ", t)
            t = re.sub(r"<[^>]+>", " ", t)
            import html as H
            t = H.unescape(t)
            t = re.sub(r"[ \t]+", " ", t)
            t = re.sub(r"\n\s*\n+", "\n", t)
            return t.strip()
        P("=== REFLECT ===")
        P(txt("reflect")[:20000])
        P("=== RECORD ===")
        P(txt("record")[:60000])
        P("RUN", g["run"]["started_at"], g["run"]["id"])
    except Exception:
        P("PAGE ERR", traceback.format_exc()[-900:])
    # B. her bets for Dec 21 games, all-time, open
    try:
        rows = db.q("SELECT * FROM bet_results")
        st = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in rows:
            gd = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            cost = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            if r["status"] in ("won", "lost", "sold"):
                ks = [("alltime", "all"), ("alltime", who)]
                if gd == DAY:
                    ks += [(DAY, "all"), (DAY, who), (DAY, who, "<70" if (r["price"] or 0) < .7 else "70+")]
                if gd == "2026-12-20":
                    ks += [("2026-12-20", "all"), ("2026-12-20", who)]
                for k in ks:
                    x = st[k]; x[0] += 1; x[1] += r["status"] == "won"; x[2] += r["pnl"] or 0; x[3] += cost
            if gd == DAY:
                P("BET", who, r["status"], (r["label"] or "")[:80], "|", r["ticker"], r["side"], "price", r["price"],
                  "n", r["contracts"], "pnl", r["pnl"], "fees", r["fees"], "sold", r["sold_price"], "settled", r["settled_value"], "day", r["day"])
        for k, x in sorted(st.items(), key=lambda kv: str(kv[0])):
            P("SUM", k, "n=%d won=%d pnl=%+.2f cost=%.2f" % tuple(x))
        op = [r for r in rows if r["status"] not in ("won", "lost", "sold")]
        for r in op:
            P("OPEN", _game_day(r), r["status"], (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], "day", r["day"])
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    # C. practice picks for Dec 21 games
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=?", (DAY,))
        gg = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        unset = defaultdict(int)
        for r in prs:
            bn = practice_reason(r, cfg) is None
            k = ("BETNOW" if bn else "PRAC", kind_name(health_kind(r)))
            if r["result"] not in ("won", "lost"):
                unset[k] += 1
                continue
            win = r["result"] == "won"
            for kk in (k, (k[0], "ALL")):
                x = gg[kk]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += r["price"] or 0; x[4] += pnl1(r["price"], win)
            if bn and not win:
                P("BNLOSS", (r["label"] or "")[:70], r["side"], r["price"], r["tier"] if "tier" in r.keys() else "")
        for k, x in sorted(gg.items(), key=lambda kv: str(kv[0])):
            P("PRAC", k, "n=%d won=%d app_exp=%.1f price_exp=%.1f pnl=%+.2f" % tuple(x))
        P("UNSETTLED_PICKS", json.dumps({"|".join(k): v for k, v in unset.items()}))
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
    # D. raw test dicts, short
    try:
        def fix(o):
            if isinstance(o, dict):
                return {str(k): fix(v) for k, v in o.items()}
            if isinstance(o, (list, tuple)):
                return [fix(v) for v in o][:40]
            return o
        for k in ("hourly_live", "ingame", "ingame_fav", "ingame_half", "college_form", "reb_yes", "threes_one",
                  "startk", "closek", "homeaway", "early_late", "waitp", "wxp", "newsrc", "kindt", "poly", "cut", "safer"):
            try:
                P("TEST", k, json.dumps(fix((g or {}).get(k)), default=str)[:4000])
            except Exception as e:
                P("TEST", k, "ERR", type(e).__name__)
    except Exception:
        P("D ERR", traceback.format_exc()[-600:])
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
