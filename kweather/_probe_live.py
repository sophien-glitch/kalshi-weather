"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEArSL1SNMW0fqcDFkd+Wwa
rFDiqfMhKK5kWmei0ZF1/SDtvfmZkmgdUEjaajfdInSzSVnniyZPR/bfHYqxQNdS
GYnUfAjg4Pq7XqpyK3MLfo1OBca0GqUSPw2p4mGn/6u6BK4ppjwOtcKXIdXAfFdw
cH80x0EORZvu8RgOi7nEZ2VBm+CIgu0jmBzwsSvh2fBIjj+DZw+1kkLgvIEQwzHZ
ZGJPn8MlLYXNxSwmcc9W7aM8DIwSkp4wBnekLAQcNnY3atsAyf3ETroFTL9xOM0T
0aVlInKv4cqdy/uy/jhEn0ZlJneFAVOdUTUpZtmdLkXjE4pLvYd0JJ4FfzeEAZbN
95sC0AtvWuwNDf6y/UJdaHg9UzBiLQBIqzV3/fvN6oOi5n92QbssJ/oVqS6kd5Er
iPv+nu41IJQL7SQf04VjDTZAKGWYojwpkXtvSXzlfhHkD/asEoh2MXRLqA/54FBv
gtheBcjwoKvv9f/rsdsXr81lVDCJ/psBhS7+2gHGhLgHAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import os, re, traceback, unicodedata
    from collections import defaultdict
    from datetime import datetime, timedelta, timezone
    from .digest import _game_day
    from .bets import summary as bsum
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from . import closing
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    try:
        P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
        rows = db.q("SELECT * FROM bet_results")
        g = defaultdict(lambda: [0, 0.0])
        for r in rows:
            if r["status"] in ("won", "lost", "sold"):
                for k in ("all", "app" if r["followed_pick"] else "own"):
                    x = g[k]; x[0] += 1; x[1] += r["pnl"] or 0
        P("TOT", {k: (v[0], round(v[1], 2)) for k, v in g.items()}, "open", sum(1 for r in rows if r["status"] == "open"), "kept", db.q("SELECT COUNT(*) n FROM bet_kept")[0]["n"])
        s = bsum(db); P("SUMMARY", s["all"]["n"], round(s["all"]["pnl"], 2))
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    try:
        from .props import norm_name
        reads = [r["f"] for r in db.q("SELECT DISTINCT fetched_at f FROM props_lines WHERE league='NBA' ORDER BY f")]
        import bisect
        players = {}
        def pl(f):
            if f not in players:
                players[f] = {r["player"] for r in db.q("SELECT DISTINCT player FROM props_lines WHERE league='NBA' AND fetched_at=?", (f,))}
            return players[f]
        prs = db.q("SELECT * FROM picks WHERE ticker LIKE 'KXNBA%' AND category='props' AND odds_at IS NULL AND market_date >= '2026-11-20'")
        g = defaultdict(lambda: [0, 0, 0.0]); days = defaultdict(int); ex = []
        for r in prs:
            if practice_reason(r, cfg) is not None:
                continue
            c = str(r["created_at"])
            i = bisect.bisect_right(reads, c) - 1
            if i < 0:
                continue
            last = reads[i]
            age = (datetime.fromisoformat(c.replace("Z", "+00:00")) - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600
            who = norm_name(str(r["label"] or "").split(" (")[0])
            if age <= 3 or who not in pl(last):
                continue
            md = str(r["market_date"])[:10]
            res = r["result"]
            k = kind_name(health_kind(r))
            for kk in (("ALL",), ("kind", k), ("day", md)):
                x = g[kk]; x[0] += 1; x[1] += res == "won"; x[2] += _pnl(r) if res in ("won", "lost") else 0
            if res not in ("won", "lost"):
                x = g[("unsettled",)]; x[0] += 1
            if len(ex) < 12:
                ex.append((md, (r["label"] or "")[:40], r["side"], r["price"], res, round(age, 1)))
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("GAP", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
        P("GAPEX", ex)
        P("READS26", [x for x in reads if x >= "2026-12-26"])
    except Exception:
        P("B ERR", traceback.format_exc()[-800:])
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        txt = unicodedata.normalize("NFKC", page_check.page_text(h))
        P("TOP", txt[:400])
        for key in ("Your real money since", "Your real money, last two game days", "You vs the app", "App picks you bet"):
            for m in list(re.finditer(re.escape(key), txt))[:3]:
                P("FIND", key, txt[m.start():m.start() + 420])
        j = txt.find("Today Sat Dec 26")
        seg = txt[j:j + 60000] if j >= 0 else ""
        for m in re.finditer(r"([A-Z][^·]{3,70}?) (?:New )?(🏀 NBA|🏈 NFL) · ([\d:]+ [AP]M)(.{0,500}?)(Buy (?:Yes|No) \d+ shares? pay up to \d+¢|You bet this[^.]{0,80})", seg):
            P("CARD", m.group(1)[-60:], "|", m.group(3), "|", m.group(5))
        k = txt.find("Skipped")
        P("COUNTS", txt[txt.find("Picks"):txt.find("Picks") + 60])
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
