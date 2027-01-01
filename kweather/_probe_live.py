"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA2435oN62IoshKeqxWrtG
9tgNbrcGlMFz5pu9qJSac3Xw8oDQDcCqxlI+KMYqu9pD+FaUnJEn4nQ5CYKLmrPE
y8BZ14X3TqAGMSmaylEITCcc1tdQ19Z04CgnZrejB0A0tuV72XaZYt5B3L5FF7tO
FYQq0sN1pCTeCQqnrS6+XWlAzlwjZtwbPSiQjvtlgG09ajoPMmQgTRbJHkCpba25
yM7vPRsQcSanswQkrCzo/4sSF2lQVbJiPGbTbLxFNsn9+hdvmGhM8CrDYaPEj5p9
JtKK2QUIZwsj7coGqILtyJWYajIhEv+OFsIKUl+4DkOSPrgDGckDo/7yHy5VaFcw
FVzvbXN4uOsGW8MrWpOKDObEVLXHnmZBh0c5x5KonnimDJkUBKmpKBA2SIY+bmbY
MQggqSfhNKf9+xqTucVYhwO404YeDBRCVxr52ldT4RKoBMvmi5ADlxVE030zmLAV
UJ85b0jATetTTXC1BIrptuIrboob+AaVnxzBVJLqoxoTAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import re, traceback, html as _h
    from datetime import datetime, timezone
    out = ['START']
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        from . import digest, page_check
        digest.write_digest(db, cfg, "/tmp/pgx_today.html")
        h = open("/tmp/pgx_today.html").read()
        P("NOW", datetime.now(timezone.utc).isoformat()[:16])
        m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", h, re.S)
        P("MORELINE", _h.unescape(m.group(0))[:400] if m else "none")
        P("BNCOUNT", page_check.betnow_cards(h))
        for chunk in h.split("<div class='sortable notbet' data-pane='picks:now'>")[1:]:
            part = chunk.split("<div class='sortable bet'", 1)[0]
            for card in part.split("<details class='pick prow")[1:]:
                attrs = card[:400]
                ck = re.search(r"data-ck='(\w+)'", attrs)
                P("CARD", ck.group(1) if ck else "-", page_check.page_text("<details class='pick prow" + card.split("</details>")[0])[:700])
        i = h.find("Odds read"); P("ODDSREAD", page_check.page_text(h[i-200:i+300]) if i > 0 else "none")
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
    try:
        for r in db.q("SELECT label, side, price, reason, odds_at, logged_at FROM picks WHERE market_date>='2027-01-01' AND label LIKE '%Thompson%' OR label LIKE '%Bane%' OR label LIKE '%Carter%' OR label LIKE '%Lopez%' OR label LIKE '%Ware%' OR label LIKE '%Maxey%' OR label LIKE '%Keyonte%' OR label LIKE '%Pritchard%' OR label LIKE '%Derrick White%' ORDER BY logged_at DESC LIMIT 30"):
            r = dict(r); import re as _re
            P("ODDS", (r["label"] or "")[:40], r["odds_at"], r["logged_at"], (_re.search(r"odds read [^)]*", r["reason"] or "") or [""])[0])
        names = ["Joel", "Embiid", "Kevin Durant", "Fred", "VanVleet", "LeBron", "James", "Keldon Johnson", "Sarr", "Riley", "Banchero", "Franz Wagner", "Cunningham", "Embiid", "LeBron", "Edgecombe", "Irving", "Kyrie", "Lively", "Durant", "VanVleet"]
        for n in names:
            rows = db.q("SELECT fetched_at, source, player, team_name, status, posted FROM injury_reports WHERE player LIKE ? ORDER BY fetched_at DESC LIMIT 1", ("%" + n + "%",))
            P("INJ", n, [dict(r) for r in rows])
        P("INJLATEST", [dict(r) for r in db.q("SELECT league, source, MAX(fetched_at) m, COUNT(*) c FROM injury_reports GROUP BY league, source")])
    except Exception:
        P("I ERR", traceback.format_exc()[-600:])
    try:
        rows = db.q("SELECT * FROM bet_results")
        if rows:
            P("BRKEYS", list(dict(rows[0]).keys()))
        for r in rows:
            r = dict(r)
            if r.get("status") not in ("won", "lost", "sold"):
                P("OPENBET", r.get("status"), r.get("kind"), r.get("day"), t[:30], (r.get("label") or "")[:70], r.get("side"), r.get("price"), r.get("contracts"))
            t = str(r.get("ticker") or "")
            if (r.get("legs") or t.startswith("KXMVE")) and str(r.get("graded_at") or "") >= "2026-12-31":
                from .digest import _game_day
                P("COMBO", _game_day(r), (r.get("label") or "")[:80], r.get("status"), r.get("day"), r.get("graded_at"), r.get("bought_at"), r.get("pnl"))
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    out.append("END")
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
