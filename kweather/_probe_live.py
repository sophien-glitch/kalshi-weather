"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtDOrfTg9sXtrwxR/ywkj
1lq5WBLTrJN2ylB1JjLUB/YhKNdk0lF0d1EhwEug2+q9emYlVBtIcufqiZOzkv3e
aDUqTegB7ej11QGdS6GQXWcX4bqcOCJZE1xSFvo94HxHwUH85iURTypel3XNpBdJ
Vzw6wUtFT+gq97u22yyC7ndpFcEAwTihSlIAmG5nkQW20FgY8qEvj/PvTL6TWdrm
FcbFVnCJpVSidY42CB5YLhhZQWu8F/SMMzM3ZwA5k9iiVBg809prfPk2sIWFWWCZ
vje1STO9Fgp0dSZ/2ZcsF4nPPyzH344M/DK5LLfN1qDm3BsUYzKSZSFACnDhh0we
QE0HAwrbPPULSvgqCaG4qhbtkqKOmJZwAm4iU7G+709dC0EZzJmSScIayYMd+hUT
HBL3S8rEyxB+d+L/h6AdPq7u9CT3gNqYvO3HPAS0tIPPz+f7Qy9jk5IAlTlKxsEe
s6mwLg+jFaZNQQZQ0KmX4EY7Kl5UCXnbze0hwtNfgF9VAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import copy, os, re, traceback, unicodedata
    from . import digest, page_check, closing
    from .learning import practice_reason
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    try:
        os.makedirs("/tmp/pgx", exist_ok=True)
        c = copy.deepcopy(cfg); c["picks"]["likely"]["show"] = 500
        digest.write_digest(db, cfg, "/tmp/pgx/a.html"); h = open("/tmp/pgx/a.html").read()
        i = h.find("<section id='picks'>"); k = h.find("</section>", i)
        t = page_check.page_text(h[i:k])
        t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
        P("HEAD", t[:300])
        NAME = re.compile(r"([A-Z][A-Za-z\.'\- ]{2,40} \([A-Za-z \.]+\)): (\d+\+ [a-z ]+?)(?= New| Ahead| Still| Hold| \u00b7| NBA| NFL)")
        ms = list(NAME.finditer(t))
        for j, m in enumerate(ms):
            chunk = t[m.end(): ms[j + 1].start() if j + 1 < len(ms) else len(t)]
            tm = re.search(r"(NBA|NFL) . ([\d:]+ [AP]M)", chunk); ch = re.search(r"(\d+)% chance", chunk)
            buy = re.search(r"Buy (Yes|No) (\d) shares? pay up to (\d+)", chunk)
            have = "HAVE" if re.search(r"You bet this|you have \d of", chunk) else ""
            drop = re.search(r"Dropped off:? ([^.]{0,90})", chunk)
            out_ = re.search(r"(ruled out|is out|Out tonight|questionable|doubtful)[^.]{0,60}", chunk, re.I)
            P("CARD", "|".join([m.group(1), m.group(2).strip(), tm.group(2) if tm else "?", (ch.group(1) + "%") if ch else "?",
                                " ".join(buy.groups()) if buy else "nobuy", have, drop.group(1) if drop else "", out_.group(0) if out_ else ""]))
        rid = db.q("SELECT MAX(run_id) m FROM evaluations")[0]["m"]
        P("RUN", rid, db.q("SELECT started_at FROM runs WHERE id=?", (rid,))[0]["started_at"])
        P("ODDS", [(r["league"], r["f"]) for r in db.q("SELECT league, MAX(fetched_at) f FROM props_lines GROUP BY league")])
        allp = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks WHERE market_date >= '2026-12-25'")}
        for code in ("MINADOSUNMU13-10", "OKCJMCCAIN3-10", "OKCBSTIRTZ14-5", "DENJMURRAY27-15", "DENNJOKIC15-15", "GSWGSANTOS15-5", "MINTLYLES", "LALJLARAVIA12-5"):
            ev = db.q("SELECT ticker, prob, price, ev_cents, flagged FROM evaluations WHERE run_id=? AND ticker LIKE ? AND side='yes' AND ticker LIKE 'KXNBAPTS%'", (rid, f"%-{code}%"))
            for e in ev:
                p = allp.get((e["ticker"], "yes"))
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
