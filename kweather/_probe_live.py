"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtlRDt4gF+4C9SVoJWTOd
P16mbouGMN3buZahGgvG29I/htQkpyifTIlgE9CZ0sxJyR5qMtgrEo01CBSSL8XW
CRN97k9IBVUwBfr6BmATwVf9fTi4GnesEVQ/wioGz6U41MRGWM5BnKKf2Sn90jym
m+L0Iu/cjMTwwjWh/j4no4Q7yI1kgvMfQzqKV2N0v+ZuVg8Hce9k7iXdWFpev5jI
y7BVKCCGA/CDrcqzenn9nwWPor8QcgS6iUilFeU6g69FrXTmnKPEL695VUA9y/gl
SdWPcON1j3APjjZ6ks3/iym7aj38pUpjUlPGchAf93sR+prZ/GR6954ClM8zWg7B
cN0YLQU5Ip7HCBImjA7Qww/R3ctAqy/k2e4vKdi9GPPrK8kRBqeKT+mhI8bH0NsN
cbnupsxYAitp3PZbqeQUhB/mUuTpk2zUNcpfvPrGTfY9x/ECivc2gx/7e0M3oDm7
uYl3wnyTKk2j4buUR4B3t7myanTF2iggf31G4hn+SMa7AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import csv, io, math, re, traceback, urllib.request
    from collections import defaultdict
    from .learning import _pnl, _cost, on_bet_now
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    def agg(rs):
        n = len(rs); won = sum(r["result"] == "won" for r in rs); exp = sum(_cost(r) for r in rs)
        var = sum(_cost(r) * (1 - _cost(r)) for r in rs); pnl = sum(_pnl(r) for r in rs)
        z = (won - exp) / math.sqrt(var) if var > 0 else 0
        return "n=%d won=%d exp=%.1f pnl=%+.2f c=%+.1f z=%+.2f" % (n, won, exp, pnl, pnl / n * 100 if n else 0, z)
    try:
        req = urllib.request.Request("https://github.com/nflverse/nfldata/raw/master/data/games.csv", headers={"User-Agent": "kalshi-weather"})
        txt = urllib.request.urlopen(req, timeout=60).read().decode()
        games = [r for r in csv.DictReader(io.StringIO(txt)) if r.get("season") in ("2026",)]
        P("GAMES 2026", len(games), "with wind", sum(1 for g in games if g.get("wind")), "with temp", sum(1 for g in games if g.get("temp")), "with total_line", sum(1 for g in games if g.get("total_line")))
        P("COLS", ",".join(list(games[0].keys())[:60]) if games else "none")
        alias = {"LAR": "LA", "JAX": "JAX", "JAC": "JAX", "WSH": "WAS", "LV": "LV", "LVR": "LV"}
        teams = {g["home_team"] for g in games} | {g["away_team"] for g in games}
        byday = defaultdict(list)
        for g in games:
            byday[g["gameday"]].append(g)
        mon = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
        def find(t):
            m = re.match(r"KXNFL\w+-(\d\d)([A-Z]{3})(\d\d)([A-Z]+)-", t)
            if not m: return None
            yy, mm, dd, code = m.groups()
            day = "20%s-%02d-%s" % (yy, mon[mm], dd)
            for g in byday.get(day, []):
                for a in (g["away_team"], alias.get(g["away_team"], g["away_team"])):
                    if code.startswith(a) or code.endswith(a):
                        return g
                for h in (g["home_team"],):
                    if code.endswith(h) or code.startswith(h):
                        return g
            return None
        rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND ticker LIKE 'KXNFL%' AND category='props'")
        P("NFL prop picks", len(rows))
        grp = defaultdict(list); miss = 0
        for r in rows:
            g = find(r["ticker"])
            if not g:
                miss += 1; continue
            side = r["side"]; bn = "bn" if on_bet_now(r, cfg) else "prac"
            roof = g.get("roof") or ""
            dome = roof in ("dome", "closed")
            wind = float(g["wind"]) if g.get("wind") not in (None, "", "NA") else None
            temp = float(g["temp"]) if g.get("temp") not in (None, "", "NA") else None
            tot = float(g["total_line"]) if g.get("total_line") not in (None, "", "NA") else None
            keys = ["dome" if dome else "outdoor"]
            if not dome and wind is not None: keys.append("wind15+" if wind >= 15 else "wind<15")
            if not dome and temp is not None: keys.append("cold<=32" if temp <= 32 else "temp>32")
            if not dome and wind is None: keys.append("wind?")
            if tot is not None: keys.append("total<=41" if tot <= 41 else ("total>=48" if tot >= 48 else "total42-47"))
            else: keys.append("total?")
            for k in keys:
                grp[(side, k)].append(r); grp[(side + "-" + bn, k)].append(r)
        P("unmatched", miss)
        for k in sorted(grp):
            P("G", k, agg(grp[k]))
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
