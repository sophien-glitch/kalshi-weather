"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAhqg0DBeIdYldEkdX2jXv
LqsHMRnuIi6nwQO2iZkNOjiay0Ka8nkAKpp6mJp19IeUwVxRUr4Csffbiy6FUJGX
1JCLPRu77vOitNi9ro5lRBA0V+HPz2mO5nl1/ekJsB+2HbiOZQLUUv0PT4ygM6Ez
KZzhAocPKAoY78aGZSJOkqfoSMZaOn9d0NMGEDirWCz1/rvoCTLe0TTAAhU2FMRe
fwh29/i9Wa6b0aj067uSOetCTCO9Km/ch15okC3ZXkqp8z1/UqlfAqmrNoNe3aBq
ycBa+bdooVSeKBeT73ecvmtNZgc6r4gr1HnfoJy8WfvuuwqeIICTCYhNo9ssrYVn
Can3rvTdZ8rveIxYNqR858Jnm4IvSBMt7IAY8KiLj8cA+VOuSat7y9YHOJsfskvo
cnafbBez7vWK3Xx72WwWhjiaQSluj49YXc0TVCvZu3KgCtrOO0iGZY0+SONIOdug
aBXrpISkmXmWqaWyiwvsv53EMhDIk6HabpcwMoW/4e+pAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback, re as _re
    from collections import defaultdict
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    from .digest import _game_day
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    def sport(t):
        t = str(t or "")
        for k, v in (("KXNFL", "NFL"), ("KXNBA", "NBA"), ("KXNCAAMB", "CBB men"), ("KXNCAAWB", "CBB women"),
                     ("KXNCAAF", "CFB"), ("KXNHL", "NHL"), ("KXMVE", "combo"), ("KXHIGH", "weather")):
            if t.startswith(k):
                return v
        return "other"
    def band(p):
        p = p or 0
        return "<50" if p < .5 else "50-70" if p < .7 else "70-86" if p < .86 else "86-93" if p < .93 else "93+"
    DAYS = ("2026-12-19", "2026-12-20")
    picks = db.q("SELECT * FROM picks WHERE market_date >= '2026-12-15'")
    pk = {(r["ticker"], r["side"]): r for r in picks}
    def find(t, sd):
        t = str(t or "")
        return pk.get((t, sd)) or pk.get((_re.sub(r"^(KX[A-Z0-9]+?)PROT-", r"\1-", t), sd))
    try:
        rows = [r for r in db.q("SELECT * FROM bet_results") if r["status"] in ("won", "lost", "sold")]
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in rows:
            d = _game_day(r)
            if d not in DAYS:
                continue
            who = "app" if r["followed_pick"] else "own"
            n = r["contracts"] or 0
            cost = (r["price"] or 0) * n + (r["fees"] or 0)
            won = r["status"] == "won"
            p = find(r["ticker"], r["side"])
            kind = kind_name(health_kind(p)) if p else ("no pick row " + str(r["ticker"]).split("-")[0])
            for k in ((d, who), (d, who, "sport", sport(r["ticker"])), (d, who, "band", band(r["price"])),
                      (d, who, "kind", kind), (d, who, "shares", "1" if n <= 1 else "2" if n <= 2 else "3-5" if n <= 5 else "6+")):
                x = g[k]; x[0] += 1; x[1] += won; x[2] += r["pnl"] or 0; x[3] += cost; x[4] += r["price"] or 0
            if who == "app" or (r["pnl"] or 0) < -2:
                P("BET", d, who, r["status"], (r["label"] or "")[:70], r["side"], r["price"], n, round(r["pnl"] or 0, 2), r["sold_price"])
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("SUM", json.dumps(k), "n=%d won=%d priceexp=%.1f pnl=%+.2f cost=%.2f" % (x[0], x[1], x[4], x[2], x[3]))
    except Exception:
        P("A ERR", traceback.format_exc()[-700:])
    try:
        g = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
        for r in picks:
            d = str(r["market_date"])[:10]
            if d not in DAYS or r["result"] not in ("won", "lost"):
                continue
            bn = practice_reason(r, cfg) is None
            win = r["result"] == "won"
            for k in ((d, "BETNOW" if bn else "PRACTICE"), (d, "BETNOW" if bn else "PRACTICE", "kind", kind_name(health_kind(r))),
                      (d, "BETNOW" if bn else "PRACTICE", "band", band(r["price"])), (d, "BETNOW" if bn else "PRACTICE", "sport", sport(r["ticker"]))):
                x = g[k]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += r["price"] or 0; x[4] += pnl1(r["price"], win)
            if bn and not win:
                P("BNLOSS", d, (r["label"] or "")[:60], r["side"], r["price"], round(r["prob"] or 0, 2))
        for k, x in sorted(g.items(), key=lambda kv: str(kv[0])):
            P("PICK", json.dumps(k), "n=%d won=%d appexp=%.1f priceexp=%.1f pnl=%+.2f" % tuple(x))
    except Exception:
        P("B ERR", traceback.format_exc()[-700:])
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
