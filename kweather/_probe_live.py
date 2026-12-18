"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtxNlMH9AFtPhqDLHTg+e
ND/RkKSuqehV3ImPvqkpD9huGuTZIldJcun1r9txONGTYJk+PU5dfsDNjI7fW/qz
ja92oRHPMxiJslOHaGmKXnuU6mhRvJazjCeZ0K801uhB5jEKh6QohZQcB9a+XPt/
F+lP31MGOkVFr90eAZTrDuMdjZNnHUrDD8rkUbhTGngJSRx4OBNog3QOBZDC3zJ/
jJztcWDRzqLPEMOOHpUVcCWvA4vssAycCItigkca7T4YQfSNvph+oMhUWsJZ53fp
+xRdEzJ+qjROOlQ5lAjaCUqt29NWmsJhjeJ6P/YR+GZhn4f8NSsTX1m//ChH04J9
4T4Z+J4Zzv2BT8tx/1A9FjrukKJc6/zSWTjLfVxiD66tp66+PQaBXmm3XZXAzvoc
4uxyeGdPv6MesdRrEli0p790u7xNZMY0uX816/5+iirtzgRuEMDKILQvb8W5AvuZ
EOOQdden+A+z4KYWNOWaHNysAGR1gCkFy7xKPPk/zkbVAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json
    from collections import Counter, defaultdict
    from . import learning as L
    from . import bets as B
    out = []
    D = "2026-12-17"
    # her bets
    cols = [c["name"] for c in db.q("PRAGMA table_info(bet_results)")]
    out.append("BRCOLS " + ",".join(cols))
    rows = db.q("SELECT * FROM bet_results WHERE day >= '2026-12-16' ORDER BY day")
    for d in ("2026-12-16", "2026-12-17", "2026-12-18"):
        rs = [r for r in rows if str(r["day"])[:10] == d]
        for f, nm in ((1, "APP"), (0, "OWN")):
            ss = [r for r in rs if (r["followed_pick"] or 0) == f]
            st = Counter(r["status"] for r in ss)
            done = [r for r in ss if r["status"] in ("won", "lost", "sold")]
            paid = sum((r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0) for r in done)
            out.append("BETS %s %s n=%d status=%s pnl=%.2f paid=%.2f" % (d, nm, len(ss), dict(st), sum(r["pnl"] or 0 for r in done), paid))
            for r in ss:
                if r["status"] != "won" or f == 1:
                    m = db.q("SELECT status, result, expiration_value FROM bet_markets WHERE ticker=?", (r["ticker"],))
                    mm = dict(m[0]) if m else {}
                    out.append("  B %s|%s|%s|%s|x%s|p=%s|fee=%s|sold=%s|%s|pnl=%s|sv=%s|mkt=%s|kind=%s" % (nm, r["label"], r["ticker"], r["side"], r["contracts"], r["price"], r["fees"], r["sold_price"], r["status"], r["pnl"], r["settled_value"], mm, r["kind"] if "kind" in cols else ""))
    s = B.summary(db)
    out.append("ALL " + json.dumps(s["all"]) + " FOL " + json.dumps(s["followed"]) + " OWN " + json.dumps(s["own"]) + " OWNPRICE " + json.dumps(s["own_by_price"]) + " open=%s" % s["open"])

    done = [r for r in s["rows"] if r["status"] in ("won", "lost", "sold") and str(r["day"]) >= "2026-11-20"]
    out.append("S20 app n=%d pnl=%.2f own n=%d pnl=%.2f" % (
        sum(1 for r in done if r["followed_pick"]), sum(r["pnl"] or 0 for r in done if r["followed_pick"]),
        sum(1 for r in done if not r["followed_pick"]), sum(r["pnl"] or 0 for r in done if not r["followed_pick"])))
    # app picks for the day
    pr = db.q("SELECT * FROM picks WHERE market_date LIKE ?", (D + "%",))
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT * FROM market_starts")}
    grp = defaultdict(list)
    for r in pr:
        w = L.practice_reason(r, cfg)
        k = L.kind_name(L.health_kind(r))
        grp[("BN" if w is None else "PR", k)].append(r)
    for (t, k), rs in sorted(grp.items()):
        fin = [r for r in rs if r["result"] in ("won", "lost") and r["price"] is not None]
        st = L.stats(fin) if fin else {"won": 0, "pnl": 0}
        oth = Counter(r["result"] for r in rs if r not in fin)
        out.append("PK %s %s n=%d fin=%d won=%d pnl=%.2f other=%s" % (t, k, len(rs), len(fin), st["won"], st["pnl"], dict(oth)))
        if t == "BN":
            for r in rs:
                sv = starts.get(r["ticker"])
                late = sv and r["created_at"] and str(r["created_at"]) > str(sv)
                if r["result"] == "lost" or late:
                    out.append("  L %s|%s|%s|p=%s pr=%s ev=%s|c=%s lf=%s st=%s late=%s|%s" % (r["label"], r["ticker"], r["side"], r["prob"], r["price"], r["ev_cents"], r["created_at"], r["last_flagged_at"], sv, late, (r["reason"] or "")[:500]))
    for t in ("BN", "PR"):
        fin = [r for k, rs in grp.items() if k[0] == t for r in rs if r["result"] in ("won", "lost") and r["price"] is not None]
        if fin:
            st = L.stats(fin)
            out.append("TOT %s n=%d won=%d pnl=%.2f avg=%.2f" % (t, st["n"], st["won"], st["pnl"], st["avg_cents"]))
    out.append("OPENPICKS " + json.dumps(Counter(str(r["market_date"])[:10] for r in db.q("SELECT market_date FROM picks WHERE result IS NULL AND market_date < ?", (D,)))))
    for mod in ("reb_yes", "threes_one", "ingame_fav"):
        try:
            m = __import__("kweather." + mod, fromlist=["stats"])
            out.append("T %s %s" % (mod, json.dumps(m.stats(db), default=str)[:1500]))
        except Exception as e:
            out.append("T %s ERR %r" % (mod, e))
    try:
        out.append("ALERTS " + json.dumps([dict(r) for r in db.q("SELECT * FROM alert_sent ORDER BY sent_at")], default=str))
    except Exception as e:
        out.append("ALERTS ERR %r" % e)
    kh = L.kind_health(db, cfg)
    for k, st in sorted(kh.items(), key=lambda x: -x[1]["n"]):
        out.append("KH %s | live=%s n=%s pnl=%.2f avg=%.2f label=%s" % (st["name"], st["live"], st["n"], st.get("pnl", 0), st.get("avg_cents", 0), st["label"]))
    ps = L.practice_summary(db, cfg)
    for k in ("live", "practice", "all", "ever"):
        v = ps[k]; out.append("PS %s n=%s pnl=%.2f avg=%.2f" % (k, v.get("n"), v.get("pnl", 0), v.get("avg_cents", 0)))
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
