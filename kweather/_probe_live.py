"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyMvacsK6hAMD0y7GIq7D
kWyWCkbi8xdr4ElzrQv+G27KQJexljXiYy7ldNBEqFyd7uGtfkkHXMm4e4Iyl3/S
GwnWsvHAxP75sOTL6O1wdJTiwaCVksQiar1DeHOXSS9EeSaF70QBczGfE7GdoLxq
ubeNjk6EhUTasJ8Xw/aFgHdf3XYFS4ykNzhmySc1OcMCv6NaBgD5vMYhXEQJb7xP
KyEIv7+5fW3VBfHEfYLKFCvMF9jkF/T7/57Qq3FzYUuq8+M3DK3i1DZkrWPvy3i1
8B4QWlPOAUMomY4+u8H817WyUwIpr/VG/M6Rk1Qc2G7zsWn4w2S3LhudDi48+z5P
jN288bru1JSELGXKc8gC8TXsOJ5KA/3xPRc8+zbx6Pmlp2Mti6sad4Y8EkQR5+bu
FllGexY2RpgOF9NOszks5bOMC20IZAVqh7GJqC9zxoF7Lx5v6Dw3m2PLOS+wuaYm
UrBKJUbxCq4sZcRV8PAtM8TgLQclCTr3S1GEzTsr9ve/AgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json
    from collections import defaultdict
    from . import learning as L
    from .gameday import _label_player
    from .sources.sgo import norm_name
    from .look import game_codes
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def pn(r):
        return (r["pnl_dollars"] or 0) / (r["stake"] or 1)
    def agg(name, rs):
        rs = [r for r in rs if r["result"] in ("won", "lost")]
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "won" for r in rs)
        exp = sum(r["prob"] or 0 for r in rs); pnl = sum(pn(r) for r in rs)
        P("  %-50s n=%4d won=%4d exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, exp, pnl, 100 * pnl / n))
    STAT = {"KXNBAPTS": "points", "KXNBAREB": "rebounds", "KXNBAAST": "assists", "KXNBA3PT": "threes"}
    rows = db.q("""SELECT * FROM picks WHERE category='props' AND result IN ('won','lost') AND market_date >= '2026-11-20'
                   AND ticker LIKE 'KXNBA%'""")
    cache = {}
    info = []
    for r in rows:
        series = str(r["ticker"]).split("-")[0]
        st = STAT.get(series)
        if not st:
            continue
        try:
            line = float(str(r["ticker"]).rsplit("-", 1)[-1])
        except ValueError:
            continue
        nm = norm_name(_label_player(r["label"]))
        if nm not in cache:
            cache[nm] = [dict(g) for g in db.q("""SELECT game_date, played, stats FROM player_games WHERE league='NBA'
                         AND norm=? AND played=1 ORDER BY game_date DESC LIMIT 120""", (nm,))]
        md = str(r["market_date"])[:10]
        prior = [g for g in cache[nm] if str(g["game_date"])[:10] < md]
        vals = []
        for g in prior:
            try:
                vals.append(float(json.loads(g["stats"] or "{}").get(st)))
            except (TypeError, ValueError):
                pass
        def ratio(k):
            v = vals[:k] if k else [x for x, g in zip(vals, prior) if str(g["game_date"])[:10] >= "2026-10-20"]
            return (sum(v) / len(v) / line) if len(v) >= 3 else None
        info.append({"r": r, "series": series, "side": r["side"], "r5": ratio(5), "r10": ratio(10), "rs": ratio(0),
                     "betnow": L.practice_reason(r, cfg) is None})
    P("A rows", len(info))
    def band(x):
        return "?" if x is None else "<1.3" if x < 1.3 else "1.3-1.8" if x < 1.8 else "1.8+"
    for (series, side) in (("KXNBAPTS", "yes"), ("KXNBAREB", "yes"), ("KXNBAAST", "yes"), ("KXNBA3PT", "yes"),
                           ("KXNBAPTS", "no"), ("KXNBAREB", "no"), ("KXNBAAST", "no"), ("KXNBA3PT", "no")):
        S = [d for d in info if d["series"] == series and d["side"] == side]
        if not S:
            continue
        P("== A %s %s" % (series, side))
        agg("all", [d["r"] for d in S])
        for k in ("r5", "r10", "rs"):
            g = defaultdict(list)
            for d in S:
                g[band(d[k])].append(d["r"])
            for b in ("<1.3", "1.3-1.8", "1.8+", "?"):
                if g.get(b):
                    agg("%s %s" % (k, b), g[b])
        if side == "yes" and series == "KXNBAPTS":
            g = defaultdict(list)
            for d in S:
                if d["r10"] is not None and d["r5"] is not None:
                    g["10<1.3 & 5<1.3" if d["r10"] < 1.3 and d["r5"] < 1.3 else "10<1.3 & 5>=1.3" if d["r10"] < 1.3 else "10>=1.3 & 5<1.3" if d["r5"] < 1.3 else "both>=1.3"].append(d["r"])
            for k in sorted(g):
                agg("AGREE " + k, g[k])
            g = defaultdict(list)
            for d in S:
                if d["betnow"]:
                    g["betnow r5 " + band(d["r5"])].append(d["r"]); g["betnow r10 " + band(d["r10"])].append(d["r"]); g["betnow rs " + band(d["rs"])].append(d["r"])
            for k in sorted(g):
                agg(k, g[k])
    # B. home vs away
    rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND market_date >= '2026-11-20'
                   AND category IN ('props','sports')""")
    g = defaultdict(list)
    for r in rows:
        a, h = game_codes(r["ticker"])
        parts = str(r["ticker"]).split("-")
        if not a or len(parts) < 3:
            continue
        mine = parts[2]
        if mine.startswith(h) and not mine.startswith(a):
            where = "home"
        elif mine.startswith(a) and not mine.startswith(h):
            where = "away"
        else:
            where = "home" if len(h) >= len(a) and mine.startswith(h) else "away" if mine.startswith(a) else "?"
        if r["category"] == "sports":
            # a game-winner ticker names the team bought on Yes; No backs the other team
            if r["side"] == "no":
                where = {"home": "away", "away": "home"}.get(where, where)
        kn = L.kind_name(L.health_kind(r))
        bn = L.practice_reason(r, cfg) is None
        g[("ALL", r["category"], where)].append(r)
        g[("KIND", kn, where)].append(r)
        if bn:
            g[("BETNOW", r["category"], where)].append(r)
            g[("BETNOWKIND", kn, where)].append(r)
        if r["category"] == "props":
            g[("PROPSIDE", str(r["ticker"]).split("-")[0][:5] + " " + r["side"], where)].append(r)
    P("== B home vs away (player's team for props, team backed for winners)")
    for k in sorted(g):
        if len(g[k]) >= 8:
            agg("%s | %s | %s" % k, g[k])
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
