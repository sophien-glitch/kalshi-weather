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
    import json, re
    from collections import Counter, defaultdict
    from . import learning as L
    out = []
    rows = db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')")
    def gd(r):
        m = re.search(r"-(\d\d)([A-Z]{3})(\d\d)", str(r["ticker"] or ""))
        return m.group(0) if m else "?"
    for f, nm in ((1, "APP"), (0, "OWN")):
        ss = [r for r in rows if gd(r) == "-26DEC17" and (r["followed_pick"] or 0) == f]
        for band, cond in (("all", lambda r: True), ("<70", lambda r: (r["price"] or 0) < 0.7), ("70+", lambda r: (r["price"] or 0) >= 0.7)):
            t = [r for r in ss if cond(r)]
            out.append("G17 %s %s n=%d won=%d lost=%d sold=%d pnl=%.2f paid=%.2f" % (nm, band, len(t), sum(r["status"]=="won" for r in t), sum(r["status"]=="lost" for r in t), sum(r["status"]=="sold" for r in t), sum(r["pnl"] or 0 for r in t), sum((r["price"] or 0)*(r["contracts"] or 0)+(r["fees"] or 0) for r in t)))
        out.append("G17 %s kinds %s" % (nm, json.dumps(Counter(str(r["ticker"]).split("-")[0] for r in ss))))
    new = [r for r in rows if str(r["graded_at"] or "") >= "2026-12-17T11:20"]
    out.append("NEWGRADED n=%d pnl=%.2f days=%s" % (len(new), sum(r["pnl"] or 0 for r in new), json.dumps(Counter(gd(r) for r in new))))
    out.append("ALLNOW n=%d pnl=%.2f" % (len(rows), sum(r["pnl"] or 0 for r in rows)))
    # thin-day picks on Bet now
    pk = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND market_date >= '2026-11-20'")
    g = defaultdict(list)
    for r in pk:
        if L.practice_reason(r, cfg) is not None:
            continue
        t = r["tier"] if "tier" in r.keys() else None
        md = str(r["market_date"])[:10]
        for w, ok in (("all", True), ("3wk", md >= "2026-11-27"), ("2wk", md >= "2026-12-04"), ("dec17", md == "2026-12-17")):
            if ok:
                g[(w, t or "none")].append(r)
                g[(w, (t or "none") + "|" + L.kind_name(L.health_kind(r)))].append(r)
                if t in ("smaller",):
                    ev = float(r["ev_cents"] or 0)
                    g[(w, "smaller|ev" + ("<2" if ev < 2 else "2-4" if ev < 4 else "4+"))].append(r)
    for k in sorted(g):
        st = L.stats(g[k])
        if st["n"] >= 3:
            out.append("TD %s %s n=%d won=%d exp=%.1f pnl=%.2f avg=%.2f" % (k[0], k[1], st["n"], st["won"], sum(float(r["price"]) + float(r["fee"] or 0) for r in g[k]), st["pnl"], st["avg_cents"]))
    out.append("TIERS " + json.dumps(Counter(str(r["tier"] if "tier" in r.keys() else None) for r in pk)))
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
