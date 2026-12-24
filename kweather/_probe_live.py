"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1cx6DqX2HfNCKyO8hPxq
7+kzmt6A7wD+C4vlmASaaXT0n2FU2CcIz2z0UMNWUxHC066VKztBN5x6QaRjbekP
9NaHU3m1ljuXpm/VlrEfpMuwteytZjR1zOikWWyRddMRXXnUPU854JgUcrOIFwfN
CS3fUiuGuuCqQ51yeRWY7qUNmMr0GcbxffgxWH3RLUMEZJ38QXxbKLbWqUkEoXB6
7AFGy8yFC1k7vnNQodqpOvwt11Go1jT3cEOFlFXKGNSo5ygZx3a43/2C1R7kGtA7
F2/M1fNS6Tkg2nVmNYaV79ShOlACU1Dvd4vrrb7bxZKP228Algf8RgENI1c3Ysh/
afGiFT8LlP94YOi2+vulJvtTrjYJC7IeKbOHrPvhwE/m5VOJ7d7NN71z4ECTIJJt
7GXC5XzBRa3F1Ieq14qn6NgADHYbzdSQR78kZvbi488TDHKi0cEWmXfWpiLM0Cqo
nIaEgVbc84iPiFE4hW1luxZwjxuXU1b7aKwD1JGRxUslAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, re, traceback, os
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    from .digest import _game_day, write_digest
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-23"
    def t(s):
        x = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return x if x.tzinfo else x.replace(tzinfo=timezone.utc)
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    g = None
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        _, g = write_digest(db, cfg, "/tmp/pgx/today.html")
        html = open("/tmp/pgx/today.html").read()
        def txt(sec):
            m = re.search(r"<section id='%s'.*?</section>" % sec, html, re.S)
            if not m:
                return "(no section %s)" % sec
            s = m.group(0)
            s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S)
            s = re.sub(r"</(p|div|tr|li|h2|h3|h4|summary|section|table)>|<br\s*/?>", "\n", s)
            s = re.sub(r"<(td|th)[^>]*>", " | ", s)
            s = re.sub(r"<[^>]+>", " ", s)
            import html as H
            s = H.unescape(s)
            s = re.sub(r"[ \t]+", " ", s)
            s = re.sub(r"\n\s*\n+", "\n", s)
            return s.strip()
        P("=== REFLECT ==="); P(txt("reflect")[:9000])
        rec = txt("record")
        a = rec.find(" Your newest"); b = rec.find(" Practice\n")
        if a > 0 and b > a:
            rec = rec[:a] + "\n[bet list cut]\n" + rec[b:]
        P("=== RECORD ==="); P(rec[:70000])
        P("RUN", g["run"]["started_at"])
    except Exception:
        P("PAGE ERR", traceback.format_exc()[-900:])
    try:
        rows = db.q("SELECT * FROM bet_results")
        st = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in rows:
            gd = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            cost = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            if r["status"] in ("won", "lost", "sold"):
                ks = [("alltime", "all"), ("alltime", who)]
                if gd == DAY:
                    ks += [(DAY, "all"), (DAY, who), (DAY, who, "<70" if (r["price"] or 0) < .7 else "70+")]
                for k in ks:
                    x = st[k]; x[0] += 1; x[1] += r["status"] == "won"; x[2] += r["pnl"] or 0; x[3] += cost; x[4] += r["price"] or 0
            if gd == DAY:
                P("BET", who, r["status"], (r["label"] or "")[:70], "|", r["ticker"][-30:], r["side"], "price", r["price"],
                  "n", r["contracts"], "pnl", r["pnl"], "sold", r["sold_price"])
        for k, x in sorted(st.items(), key=lambda kv: str(kv[0])):
            P("SUM", k, "n=%d won=%d pnl=%+.2f cost=%.2f sumprice=%.2f" % tuple(x))
        for r in rows:
            if r["status"] not in ("won", "lost", "sold") and _game_day(r) >= "2026-12-21":
                P("OPEN", _game_day(r), r["status"], (r["label"] or "")[:60], r["side"], r["price"], r["contracts"])
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=?", (DAY,))
        gg = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        unset = defaultdict(int)
        for r in prs:
            bn = practice_reason(r, cfg) is None
            k = ("BETNOW" if bn else "PRAC", kind_name(health_kind(r)))
            if r["result"] not in ("won", "lost"):
                unset["%s|%s|%s" % (k[0], k[1], r["result"])] += 1
                continue
            win = r["result"] == "won"
            for kk in (k, (k[0], "ALL")):
                x = gg[kk]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += r["price"] or 0; x[4] += pnl1(r["price"], win)
            if bn and not win:
                P("BNLOSS", (r["label"] or "")[:75], r["side"], r["price"], r["tier"], "|", (r["reason"] or "")[:140])
        for k, x in sorted(gg.items(), key=lambda kv: str(kv[0])):
            P("PRAC", k, "n=%d won=%d app_exp=%.1f price_exp=%.1f pnl=%+.2f" % tuple(x))
        P("UNSETTLED", json.dumps(unset))
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        runs = db.q("SELECT id, started_at FROM runs WHERE kind='update' AND started_at >= '2026-12-23T11:00'")
        late = old = tot = 0
        ex = []
        for rn in runs:
            t0 = t(rn["started_at"])
            for r in db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged IN (1,2)", (rn["id"],)):
                if practice_reason(r, cfg) is not None:
                    continue
                tot += 1
                s = starts.get(r["ticker"])
                if s and t(s) < t0 - timedelta(minutes=31):
                    late += 1
                    if len(ex) < 5:
                        ex.append(("late", (r["label"] or "")[:50], rn["started_at"][11:16], s[11:16]))
                oa = r["odds_at"] if "odds_at" in r.keys() else None
                if oa and r["category"] == "props" and str(r["ticker"]).startswith("KXNBA") and t(oa) < t0 - timedelta(hours=3):
                    old += 1
                    if len(ex) < 8:
                        ex.append(("old", (r["label"] or "")[:50], rn["started_at"][11:16], str(oa)[11:16]))
        P("FLAGCHECK runs=%d betnow_rows=%d after_start=%d old_odds=%d" % (len(runs), tot, late, old), json.dumps(ex))
    except Exception:
        P("D ERR", traceback.format_exc()[-600:])
    try:
        def fix(o):
            if isinstance(o, dict):
                return {str(k): fix(v) for k, v in o.items()}
            if isinstance(o, (list, tuple)):
                return [fix(v) for v in o][:30]
            return o
        for k in ("safer", "hourly_live", "early_late", "startk", "closek", "homeaway"):
            P("TEST", k, json.dumps(fix((g or {}).get(k)), default=str)[:3000])
    except Exception:
        P("E ERR", traceback.format_exc()[-600:])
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
