"""TEMP probe (deleted after): page pieces, encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtqnu7uTwtynuuFPfoTeD
/95VjDycZfNpTswB0Kz75i8tmtlCLMHEMQW1OkuPRNqGsWs5vBrxeuevuNAeN9ab
LpDpjQjBmDDX0khyzxPV4nnEUD7m+LHozbSqsQ9I7TpIN4AGGeeo9A+gafEpHYND
oUyLB3onq6Evm2bwes2CVWtXCS+bWTPJ+IpdEeFTJ/8vW4hKIlCXevrMfvM7dXRo
Czp25ALdOlu66NYhwJ/KO/mOerBwCgwYOo7brFbXFLC0TU1/VKKnkJfuEVyYFsr6
zD4r63w6VDr5I5IRz1FB2PZbgQLUJQoBEVoTYLJV7wR7dNviEsodrjbk6u01BJJG
Ef16NZiYiKGCk3eKBhu+5y96ZKZ45wD53jvQQdB+fosjNf3jcJqoaeLI4oS/CxqA
M1+fwW6ZsyiPN0iniIpynvm0oVY0dpgye7e10+IBBVnIdcoffzLEbEZ9v8FkiDn6
bzyE6hgXiQPVIJdb/5nf5FULh8B4snXZwM7vQEgk2/qFAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import re
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    from . import learning
    from .page_check import page_text
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    ET = timezone(timedelta(hours=-5))
    def T(s):
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    from .digest import write_digest, _dropped_words
    path, g = write_digest(db, cfg, "/tmp/probe_page.html")
    html = open(path).read()
    k = html.find("Your real money since")
    if k >= 0:
        P("MYBETS", page_text(html[k - 0:html.find("</small></div>", k) + 14]))
    for p in (g.get("earlier") or []):
        if p["held"]:
            continue
        P("  SKIP", p["label"], "|", p["side"], "now", p["price"], "first", p["logged_price"], "md", p["market_date"], "|",
          _dropped_words(p["ev_cents"]))
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    picks = [dict(r) for r in db.q("SELECT * FROM picks WHERE category='props' AND market_date >= '2026-12-14'")]
    tks = list({r["ticker"] for r in picks})
    ev = defaultdict(list)
    for a in range(0, len(tks), 400):
        ch = tks[a:a + 400]
        for r in db.q("SELECT ticker, side, evaluated_at, odds_at, price, fee, prob, ev_cents, flagged FROM evaluations WHERE ticker IN (%s)" % ",".join("?" * len(ch)), ch):
            ev[(r["ticker"], r["side"])].append(dict(r))
    cnt = Counter(); ex = defaultdict(list)
    for r in picks:
        st = starts.get(r["ticker"])
        st = T(st) if st else None
        on = None
        for e in sorted(ev[(r["ticker"], r["side"])], key=lambda x: x["evaluated_at"]):
            if st and T(e["evaluated_at"]) >= st:
                break
            if not e["flagged"]:
                continue
            chk = dict(r); chk.update(price=e["price"], fee=e["fee"], odds_at=e["odds_at"], evaluated_at=e["evaluated_at"],
                                      logged_at=r["created_at"], prob=e["prob"], ev_cents=e["ev_cents"])
            why = learning.practice_reason(chk, cfg)
            if why is None:
                on = e
            elif on is not None:
                cnt[why] += 1
                ex[why].append((r["label"], r["side"], on["price"], e["price"], T(on["evaluated_at"]).astimezone(ET).strftime("%a %-I:%M %p"),
                                T(e["evaluated_at"]).astimezone(ET).strftime("%a %-I:%M %p"), r["result"]))
                break
    P("VANISHED Dec 14-20 props, on Bet now then practice before the start:", dict(cnt))
    for why, xs in ex.items():
        for x in xs[-4:]:
            P("  EX", why, "|", x)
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
