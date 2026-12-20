"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvqVrqJIahfM776PQOpT5
GXNHBvscls0JukTdIqG2qd91nk20QzUvEOeH6+mpkPVgVXzeWKDhY1bGylPy4I7/
6i5KKU5jHS1Ctq+gjQVLPDe0ufsT5isWzmz67AtJdcAQO9VbYRHR/I1Zv6T+h12m
/n4AB6ytB7TBNNk7DhGgUirQIJEJlHRjIn9u+PHiXKSQefL/Ebz0UAJOi8+R9P28
u92z67/XVMhOTCj9gVKzovyedC/Tp09J4nLXAlErFyIWoVnNn4RFGkE2Y0ZuKSBY
nzKCc8CmgIT1P81CVhKKWNY2eBBtdHcYxWKjAPfKlIzAwDVww30qAEsp4KAl2HH7
vB+hl4Majzq+z1GrBEOHVBuy6SjQdViKDrV/W1smZ/ZEsN0CHMREM6qKtwr/yA2a
5x4NOIe+lb5szpoWThshSzW7R5kyck8TXyNHgTpvW8RN492ShIiCF7Jk/vKULLkS
Tc5vPBRoa+4J8nztwDcDSSb7zSN4E0BYU6q9ESAUAU+BAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json
    from collections import Counter
    from datetime import datetime, timedelta, timezone
    from . import digest
    from .started_keep import start_of, STARTED, kept, settings, _when
    from .learning import practice_reason
    out = []
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    pick_sql = """SELECT e.*, p.price AS logged_price, p.prob AS logged_prob, p.created_at AS logged_at,
                    p.run_id AS logged_run, p.tier AS tier, w.app_yes, w.market_yes,
                    k.yes_bid AS k_yes_bid, k.yes_ask AS k_yes_ask, k.no_bid AS k_no_bid,
                    k.no_ask AS k_no_ask, k.volume AS k_volume
                    FROM evaluations e JOIN picks p ON p.ticker=e.ticker AND p.side=e.side
                    LEFT JOIN weather_blend w ON w.run_id=e.run_id AND w.ticker=e.ticker
                    LEFT JOIN pick_marks k ON k.ticker=e.ticker
                    WHERE e.run_id=? AND """
    runs = db.q("SELECT * FROM runs WHERE kind='update' AND started_at >= '2026-12-19T21:00' ORDER BY id")
    c = Counter(); ex = []
    s = settings(cfg)
    for run in runs:
        rid = run["id"]
        now = _when(run["started_at"])
        picks = db.q(pick_sql + "e.flagged=1 ORDER BY e.ev_cents DESC", (rid,))
        shown = {(p["ticker"], p["side"]) for p in picks}
        earlier = [dict(r) for r in db.q(pick_sql + "e.flagged=0 AND e.ev_cents IS NOT NULL AND e.price > 0", (rid,))
                   if (r["ticker"], r["side"]) not in shown and r["tier"] != "paused"]
        ks = kept(db, cfg, run, earlier, starts)
        c["kept_total"] += len(ks)
        for k in ks:
            c["kept_betnow" if practice_reason(k, cfg) is None else "kept_practice"] += 1
            if practice_reason(k, cfg) is None:
                held = bool(db.q("SELECT 1 FROM bet_results WHERE ticker=? AND side=? LIMIT 1", (k["ticker"], k["side"])))
                ex.append(("BN", run["started_at"][11:16], k["ticker"][:40], k["side"], k.get("mins_in"), k.get("tier"), k["flagged"], "held" if held else "not_held"))
            if len(ex) < 0:
                ex.append((run["started_at"][11:16], k["ticker"][:38], k["side"], k.get("mins_in"), round(k["price"], 2), k.get("tip_price")))
        for r in earlier:
            if r.get("skip_reason") != STARTED:
                continue
            st = start_of(r["ticker"], starts)
            if not st or not (st - timedelta(minutes=10) <= now < st + timedelta(minutes=30)):
                c["e_out_of_window"] += 1; continue
            evs = db.q("""SELECT evaluated_at, prob, price, flagged, skip_reason FROM evaluations
                          WHERE ticker=? AND side=? ORDER BY evaluated_at DESC LIMIT 40""", (r["ticker"], r["side"]))
            before = [x for x in evs if (_when(x["evaluated_at"]) or now) <= st and x["price"] is not None]
            pre = next((x for x in before if x["skip_reason"] != STARTED), None)
            if not pre:
                c["e_no_pre"] += 1; continue
            if pre["flagged"] not in (1, 2):
                c["e_pre_not_pick flag%s" % pre["flagged"]] += 1; continue
            bn = practice_reason(r, cfg) is None
            tip = before[0]["price"]
            if abs(r["price"] - tip) * 100 > s["cents"] + 1e-6:
                c["e_price_moved betnow=%s" % bn] += 1; continue
            c["e_pass_price betnow=%s" % bn] += 1
            if False:
                ex.append(("cand", run["started_at"][11:16], r["ticker"][:38], r["side"], pre["flagged"], round(pre["prob"], 3), r["price"], tip, str(st)[11:16]))
    for k, n in sorted(c.items()):
        out.append("%5d %s" % (n, k))
    out.append("EX " + json.dumps(ex, default=str))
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
