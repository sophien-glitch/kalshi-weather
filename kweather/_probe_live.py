"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAz5xKqZaR181yTjWWgpMl
Mf5CdCnfvCcPMjkTZK6jtwRTNMfpOgsH4g+I0u4pHlprVEw4nFk+FFFZu/c9vmNp
oioMAhmD3SlXoKl06e/NwIAF4vwq5mhWPQDDDlv+l1z4hAc7/skgtogMhDaQsn4g
OGYWK3L5kS6IOtJIhqqUt79sMIQjqU87cfVYEMMDnj5Cc19cDKETxcUGJeiZIyXj
juny1ckFzDVBMfunWbzYTkyPDMWM89vP3jxRQ9JKg8xJGXTEt4ZvUkAcwNYFqAKK
oHktJmbZnDc5XoZo9Pq213pTVdl8AtBY7e+gN3vxq3zikRT6LpM5rl2NRddFk65o
cDYCJ6sil6/gt8uw80psi1LPL09Ol90hmDpZmeqTAtlhIo8M+vt/WGwRVGgQC2Pu
0LFAsv840Z4Peo8vQiYJsiWax9nd+t1a2KNOZiN+DXq06zE1nEpc9RvR1UBMw335
0LKbSqZ6MsiebpLScsIRz+Pq/SGmOhal47UQMg/gbczfAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import copy, os, re, traceback
    from . import digest, page_check, closing
    from .learning import practice_reason
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    try:
        closing.use_db(db)
    except Exception:
        pass
    NAME = re.compile(r"([A-Z][A-Za-z\.'\- ]{2,40} \([A-Za-z \.]+\)): (\d+\+ [a-z ]+?)(?= New| Ahead| Still| ·|$)")
    def cards(c, tag):
        os.makedirs("/tmp/pgx", exist_ok=True)
        path = f"/tmp/pgx/{tag}.html"
        digest.write_digest(db, c, path); h = open(path).read()
        i = h.find("<section id='picks'>"); k = h.find("</section>", i)
        t = page_check.page_text(h[i:k])
        ms = list(NAME.finditer(t)); res = []
        for j, m in enumerate(ms):
            chunk = t[m.end(): ms[j + 1].start() if j + 1 < len(ms) else len(t)]
            tm = re.search(r"(NBA|NFL) · ([\d:]+ [AP]M)", chunk); ch = re.search(r"(\d+)% chance", chunk)
            buy = re.search(r"Buy (Yes|No) (\d) shares? pay up to (\d+)¢", chunk)
            have = "you have" if re.search(r"You bet this|you have \d of", chunk) else ""
            res.append((m.group(1), m.group(2).strip(), tm.group(2) if tm else "?", tm.group(1) if tm else "?",
                        ch.group(1) if ch else "?", buy.groups() if buy else None, have))
        return t, res
    try:
        t1, capped = cards(cfg, "a")
        c = copy.deepcopy(cfg); c["picks"]["likely"]["show"] = 500
        t2, allc = cards(c, "b")
        shown = {(a, b) for a, b, *_ in capped}
        P("HEAD", t1[:260])
        for nm, line, tm, lg, ch, buy, have in allc:
            P("CARD", "|".join([nm, line, lg, tm, ch + "%", " ".join(buy) if buy else "nobuy", have, "shown" if (nm, line) in shown else "HIDDEN"]))
        rid = db.q("SELECT MAX(run_id) m FROM evaluations")[0]["m"]
        P("RUN", rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"])
        pt = db.q("SELECT league, MAX(fetched_at) f FROM props_lines GROUP BY league")
        P("ODDS", [(r["league"], r["f"]) for r in pt])
        # dropped: today's 1:14 PM names, why now
        allp = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks WHERE market_date >= '2026-12-25'")}
        for code in ("LALJLARAVIA12", "MINADOSUNMU13", "OKCJMCCAIN3", "OKCBSTIRTZ14", "DENJMURRAY27", "DENNJOKIC15", "GSWGSANTOS15"):
            ev = db.q("SELECT ticker, side, prob, price, ev_cents, flagged FROM evaluations WHERE run_id=? AND ticker LIKE ? AND side='yes'", (rid, f"%-{code}-%"))
            for e in ev:
                p = allp.get((e["ticker"], e["side"]))
                P("TRACK", e["ticker"], "flagged=%s prob=%.3f price=%s ev=%s why=%s" % (e["flagged"], e["prob"] or 0, e["price"], e["ev_cents"], practice_reason(p, cfg) if p else "-"))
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
