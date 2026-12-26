"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA37debmQucrfHkWCerRgR
Dl29smqKPvRaQIvQL1VHFLT49CYNQj5Gubfs+WuQ8DMaGkwo1GscuaOZ3JaIdL4o
ugdsVTdILB2DLC+ICBaPI6vPCDzj3JmpWmsxXXnzC6g/BZaLg32usnwYvIJeW6OT
9EGbvdZCzveXmDsGg+IGDBDs75OB3I/UlLOSvKkgB3KWn/uBT7B9rjEZDVtWImcb
eZPEmil4WHET2DprR69aTdNKzJ//8AMjjLJ4dW4bJxy3rlYWKWVXNhvF1Sd4A7lX
Ij1Yxawo5JlmlVUk5j0TOCzTpj7s9t4G7gcKpfpMQ9JpCfLf//PckoUmAgCtnkE6
NYXxejAqTWOaReFexn7TIOd8cSvDlcQ6BgwJKTTGkD0aUqHphGjudkAWL/VhoMN4
ExjsJMc6bnN/HwxE16saDAQCgXkxF90z+5lyryeDm4edZInCyvkg/upuiqM+QdKH
PwlLm8SCm2JVUjpxefuJcJ0d9Bn/D5lkKmYazr8bNV5nAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback, unicodedata, math
    from collections import defaultdict
    from . import closing, playerstats
    from .learning import practice_reason, health_kind, kind_name, _pnl
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    try:
        P("INJ", [dict(r) for r in db.q("SELECT * FROM injury_reports WHERE league='NFL' AND (norm LIKE '%chase brown%' OR norm LIKE '%perine%' OR team_name LIKE '%Bengals%')")][:12])
        P("SEEN", [dict(r) for r in db.q("SELECT * FROM injury_seen WHERE league='NFL' AND norm LIKE '%brown%'")])
        P("FETCHED", [dict(r) for r in db.q("SELECT * FROM stats_fetched WHERE league='NFL'")])
        sc = (cfg.get("props") or {}).get("stats") or {}
        lsc = {**sc, **((sc.get("by_league") or {}).get("NFL") or {})}
        from datetime import datetime, timezone
        info = playerstats.LeagueInfo(db, "NFL", lsc, datetime.now(timezone.utc))
        for who in ("chase brown", "samaje perine"):
            g = [(x["game_date"], x["played"], x["stats"].get("rush_attempts"), x["stats"].get("rushing_yards")) for x in info.recent(who)][:6]
            P("RECENT", who, info.team(who), g)
        P("MATESOUT", info.key_mates_out("samaje perine", "rushing_yards"), info.status("chase brown"))
        for r in db.q("SELECT * FROM picks WHERE label LIKE '%Perine%' AND market_date='2026-12-26'"):
            P("PICK", r["label"][:70], r["side"], r["price"], r["prob"], r["ev_cents"], r["created_at"], r["tier"] if "tier" in r.keys() else "", "|", (r["reason"] or "")[:700])
        ev = db.q("SELECT evaluated_at, side, price, prob, ev_cents, flagged, skip_reason FROM evaluations WHERE ticker LIKE '%PERINE%' AND evaluated_at >= '2026-12-26T19' ORDER BY evaluated_at")
        P("EVALS", [tuple(dict(e).values()) for e in ev][-8:])
    except Exception:
        P("A ERR", traceback.format_exc()[-900:])
    try:
        rows = db.q("SELECT * FROM picks WHERE ticker LIKE 'KXNFL%' AND category='props' AND side='no' AND result IN ('won','lost') AND price IS NOT NULL")
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in rows:
            rs = r["reason"] or ""
            mate = bool(re.search(r"Out for |Without [A-Z]| is out; picking up", rs))
            bn = practice_reason(r, cfg) is None
            stat = str(r["ticker"]).split("-")[0].replace("PROT", "")
            win = r["result"] == "won"; p = float(r["price"])
            for k in (("ALL", mate), ("BN" if bn else "PR", mate), (stat, mate)):
                x = g[k]; x[0] += 1; x[1] += win; x[2] += p; x[3] += _pnl(r); x[4] += p * (1 - p)
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("MATE", k, "n=%d won=%d priced=%.1f pnl=%+.2f z=%+.2f" % (x[0], x[1], x[2], x[3], (x[1] - x[2]) / math.sqrt(x[4]) if x[4] else 0))
    except Exception:
        P("B ERR", traceback.format_exc()[-900:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = unicodedata.normalize("NFKC", page_check.page_text(h))
        P("TOP", txt[:200])
        for m in list(re.finditer("Samaje Perine", txt))[:3]:
            P("FIND", txt[max(0, m.start() - 100):m.start() + 900])
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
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
