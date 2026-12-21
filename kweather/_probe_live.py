"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApWqsPsA9sSIdcySArZBR
i/UkICUun1ZbSHhnuX4p5/YvkJHZXzW9Jn+BqG9ki3W2Rv9KxoCeJ36n9WRN+b0T
iofJMAnIgIohPdgvSLpnfspM3KBpRljGreZsprTgyUevOr4S/kRN7fsRL8Y5gSCQ
DjqtUNIZAmCF6kpn7Ov5Y3W3TBW7MV/s2vQ4Hr3f0P6GMkkfcUQan9pCHks892IN
tGmqfE1D5DhSx70P4TjRTpVJxwBVCoqX1x/0P+ItYWUKZt0R5zVcLDyPQs1J/8Xf
e/DGjcRwafc82k01F+nDAFU5ghGnBqVXHBNWolwak2djkmPYh2nLZxNWy9VOOje+
M+CJkvexf+lHMoTaLZbGS9AqIgmPjPb+2uRuBUNCFIdmyd98Dj+12SPoMVVtWyre
/L7RDStvvcaF+aah7WsVmXfDOHgPktm7pKCs8MTF1w2YoCmd1yp0qbXv8Exs698A
lu1nVXg7A8DfPh9cAVvi7bQ0RIqUuq2Ad77zegpC5QeRAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict, Counter
    from .learning import kind_health, practice_summary, practice_reason, health_kind, kind_name
    from .digest import _kind_group
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        kh = kind_health(db, cfg)
        ps = (practice_summary(db, cfg) or {}).get("groups") or {}
        allst = [("K", k, st) for k, st in kh.items()] + [("G", k, st) for k, st in ps.items()]
        short = []
        for src, k, st in allst:
            grp = _kind_group(st)
            keep = {x: st.get(x) for x in ("name", "n", "won", "pnl", "avg_cents", "days", "need_days", "add7", "drop7", "next", "level", "span", "weekly", "live", "label")}
            if grp in ("short", "close"):
                P("GRP", grp, src, json.dumps(keep, default=str))
            if grp == "short":
                short.append((src, k, st))
        picks = db.q("SELECT * FROM picks WHERE market_date >= '2026-11-09'")
        for src, k, st in short:
            name = st.get("name")
            if src == "K":
                rows = [r for r in picks if health_kind(r) == k]
            else:
                rows = [r for r in picks if practice_reason(r, cfg) == k]
            why = Counter(practice_reason(r, cfg) or "BETNOW" for r in rows)
            wk = Counter(str(r["market_date"])[:10] for r in rows)
            byw = defaultdict(int)
            from datetime import date
            for d, c in wk.items():
                try:
                    y = date.fromisoformat(d).isocalendar()
                    byw["%d-W%02d" % (y[0], y[1])] += c
                except ValueError:
                    pass
            sers = Counter(str(r["ticker"]).split("-")[0] + "|" + r["side"] for r in rows)
            P("SHORT", name, "rows=%d" % len(rows), "fin=%d" % sum(1 for r in rows if r["result"] in ("won", "lost")),
              json.dumps(dict(sorted(byw.items()))), json.dumps(why.most_common(6)), json.dumps(sers.most_common(4)))
            # same series, all sides and all reasons: how many logged picks per week, and evaluations in the last 7 days
            for ss in [s for s, _ in sers.most_common(2)]:
                ser, sd = ss.split("|")
                allr = [r for r in picks if str(r["ticker"]).startswith(ser + "-") and r["side"] == sd]
                w2 = Counter(practice_reason(r, cfg) or "BETNOW" for r in allr)
                P("SERIES", ss, "picks_since_nov9=%d" % len(allr), json.dumps(w2.most_common(6)))
                ev = db.q("""SELECT COUNT(DISTINCT ticker) n, COUNT(DISTINCT CASE WHEN flagged=1 THEN ticker END) f
                             FROM evaluations WHERE ticker >= ? AND ticker < ? AND side=? AND evaluated_at >= '2026-12-14'""",
                          (ser + "-", ser + "-~", sd))
                P("EVAL7D", ss, dict(ev[0]) if ev else None)
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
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
