"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyJIzZDx9khUJS5/0UrvS
7VcFMte+gC30huiQXVAEDsTVQtM5M7ObwhShN5Yem/OM+L2VKUFXK1rq+t75LwmV
sSAcLehT08tFmNz2NlCSwS4AOwMtSqeUOGBDx+MICCrCHPMeek3EuqVvppOBDbI4
sVTnRx4htagG1x3mFNl1FAepjyED8qVk3krFrRoXBDBuugvVmiO9apx4dBJt5mFk
NNsoYKUsrLfgT4X/BXSxrsc0pxqdVTtJ1KhKmQmovs2L/BM4aau6spxNJmtmy/MO
EhlDokRe3szoU0QS+dHDEcOKvblbDQTnx4Pau19WA1y38Vw5b8HaYiVV6WNG5Coa
cDyOHIKvUo2pPnge5hrVKMANWRld30wwWsU5lCvgEu//Mje1BUoYArNeMF+YHrVv
NzuOM11Y8Dmkz1VNWBXDm1PD0LaNJOrfEBW9M7AbZw5Bp197bdjtn7qypSMLqrSJ
pZJX7ZanwC0jsLLYAwWZprNb0+hr6sbkhEU5nDubdp6VAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    from . import digest
    from .bets import summary as bets_summary
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    try:
        P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
        b = bets_summary(db)
        rows = b["rows"]
        keys = list(rows[0].keys()) if rows else []
        P("KEYS", keys)
        today = [r for r in rows if digest._game_day(r) == "2026-12-25"]
        for r in today:
            d = dict(r)
            P("BET", "|".join(str(d.get(k)) for k in ("label", "ticker", "side", "price", "contracts", "fees", "status", "pnl", "sold_price", "followed_pick", "kind", "legs", "at", "day")))
        fin = [r for r in today if r["status"] in ("won", "lost", "sold")]
        opn = [r for r in today if r["status"] not in ("won", "lost", "sold")]
        P("TODAY settled n=%d pnl=%+.2f | open n=%d cost=%.2f" % (len(fin), sum(r["pnl"] or 0 for r in fin), len(opn), sum((r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0) for r in opn)))
        alld = [r for r in rows if r["status"] in ("won", "lost", "sold")]
        P("ALLTIME n=%d pnl=%+.2f app n=%d pnl=%+.2f own n=%d pnl=%+.2f" % (len(alld), sum(r["pnl"] or 0 for r in alld),
          sum(1 for r in alld if r["followed_pick"]), sum(r["pnl"] or 0 for r in alld if r["followed_pick"]),
          sum(1 for r in alld if not r["followed_pick"]), sum(r["pnl"] or 0 for r in alld if not r["followed_pick"])))
        # history by price band, own vs app, kind
        g = defaultdict(list)
        for r in alld:
            p = r["price"] or 0
            band = "<50" if p < .5 else ("50-70" if p < .7 else ("70-86" if p < .86 else ("86-93" if p < .93 else "93+")))
            src = "app" if r["followed_pick"] else "own"
            kind = (dict(r).get("kind") or "single")
            sport = "NFL" if "NFL" in (r["ticker"] or "") else ("NBA" if "NBA" in (r["ticker"] or "") else "other")
            for k in (("band", band), ("src-band", src, band), ("kind", kind), ("sport", sport), ("sport-src", sport, src), ("shares", "1" if (r["contracts"] or 0) <= 1 else ("2-3" if r["contracts"] <= 3 else "4+"))):
                g[k].append(r)
        for k in sorted(g):
            rs = g[k]
            P("HIST", k, "n=%d won=%d pnl=%+.2f cost=%.2f" % (len(rs), sum(1 for r in rs if r["status"] == "won"), sum(r["pnl"] or 0 for r in rs), sum((r["price"] or 0) * (r["contracts"] or 0) for r in rs)))
        # games' start times
        st = db.q("SELECT * FROM sqlite_master WHERE name LIKE '%start%' OR name LIKE '%gameday%'")
        P("TABLES", [r["name"] for r in st])
    except Exception:
        P("ERR", traceback.format_exc()[-1200:])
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
