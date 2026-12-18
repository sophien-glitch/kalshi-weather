"""TEMP probe (deleted after): after-tip-off study, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyZNFqXomyb5+1GeBLSqk
wmzbWO8AXrAauGM/DisqIWS8/WY9mqavE5I2iaA2rJW2+XtrkurRCA5T60kJ9LTg
RP0Ubr0UudPTraVrWqaT+Ot/VWhRvppHs5AJayfLKlVJlNrYM+Y9OlwhVlTvYMeO
679CuEm6qdTTenKSr7GTkOKpr1KTabME457xehPXQ0TTfcSEtrOskwZwr2Zq+lx5
hmf34XHJg3LxbQK/K7fwk+bjVuRTRw0QCZ4KE9wXAfdUqdqzeVt8pUUefm8IDUqp
vr9dEQo2YHKDOu2VOPo6uICOEiBB0qfG3W1EMkVIDi3vD0zG6tg4DE6AQeYw3uud
wUXncT2MAcKOGsNcqVnQZc5p4lWofPJxnf9rlaLXnAjVveNu8JDGaHkcn8fk1BbE
p4pSkri1Obroi4j5e46W7dbgCCgt9kvOLYSjqH8d51SrcNWtPLi8wW6PsSJZ4cmW
ZwY3zCCSVU+snR0iTbNOoYogCSKWxWU3EPclw8dslGpzAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    from collections import defaultdict
    from .ingame import _fee
    P = print
    rows = db.q("""SELECT s.*, t.result AS res FROM ingame_snaps s LEFT JOIN settlements t ON t.ticker=s.ticker
                   WHERE s.kind='prop' ORDER BY s.snapped_at""")
    P("prop snaps", len(rows), "markets", len({r["ticker"] for r in rows}))
    FB = [(0, .15), (.15, .3), (.3, .5), (.5, .75), (.75, 1.01)]
    def fb(f):
        f = f or 0
        return next(("%.2f-%.2f" % b for b in FB if b[0] <= f < b[1]), "x")
    dec = defaultdict(lambda: [0, 0, 0, 0, 0])  # n, hit, yes_ask>=97, not hit but yes ask>=97, kalshi<=3 & not hit
    cal = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0, 0.0])
    first = {}
    for r in rows:
        k = fb(r["frac"])
        res = (r["res"] or "").lower()
        hit = r["have"] is not None and r["line"] is not None and r["have"] >= r["line"]
        d = dec[k]
        d[0] += 1; d[1] += hit
        ya = r["yes_ask"]
        if ya is not None:
            d[2] += ya >= 0.97
            d[3] += (ya >= 0.97) and not hit
            d[4] += (r["yes_bid"] is not None and r["yes_bid"] <= 0.03) and not hit
        if res in ("yes", "no") and r["yes_bid"] is not None and ya is not None and not hit:
            mid = (r["yes_bid"] + ya) / 2
            y = res == "yes"
            c = cal[k]
            c[0] += 1; c[1] += y; c[2] += r["chance_yes"]; c[3] += mid
            c[4] += (r["chance_yes"] - y) ** 2; c[5] += (mid - y) ** 2
        if hit:
            continue
        for side, ch, cost in (("yes", r["chance_yes"], ya),
                               ("no", 1 - r["chance_yes"], 1 - r["yes_bid"] if r["yes_bid"] is not None else None)):
            if cost is None or not (0.02 <= cost <= 0.98) or (r["ticker"], side) in first:
                continue
            if ch - cost - _fee(cost) >= 0.05:
                first[(r["ticker"], side)] = (k, cost, res, side)
    P("-- by share of game played: snaps, line already hit, yes ask 97c+, 97c+ but not yet hit, yes bid 3c- and not hit")
    for k in sorted(dec):
        P("  ", k, dec[k])
    P("-- not-yet-hit snaps, settled: n, came yes, app live chance avg, kalshi mid avg, brier app, brier kalshi (lower better)")
    for k in sorted(cal):
        n, y, a, m, ba, bk = cal[k]
        P("   %s n=%d yes=%.2f app=%.2f kalshi=%.2f brier app=%.3f kalshi=%.3f" % (k, n, y / n, a / n, m / n, ba / n, bk / n))
    edge = defaultdict(lambda: [0, 0, 0.0, 0])
    for (tk, side), (k, cost, res, s) in first.items():
        e = edge[k]
        if res not in ("yes", "no"):
            e[3] += 1
            continue
        wn = res == s
        e[0] += 1; e[1] += wn; e[2] += (1 - cost if wn else -cost) - _fee(cost)
    P("-- live model 5c+ edge, first moment per market and side, 1 share after fee: n, won, pnl, open")
    for k in sorted(edge):
        P("  ", k, [round(x, 2) if isinstance(x, float) else x for x in edge[k]])
    return ""


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            _summary(db, cfg)
        except Exception:
            import traceback
            print("ERR " + traceback.format_exc())
    t = buf.getvalue()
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
