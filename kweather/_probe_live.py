"""TEMP probe (deleted after): page pieces and counting-change effect, encrypted with a one-time public key."""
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
    from collections import defaultdict
    from datetime import datetime, timezone
    from . import closing, learning
    from .page_check import page_text
    from .storage import DB
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    # A. the page as an update would build it now
    from .digest import write_digest
    path, g = write_digest(db, cfg, "/tmp/probe_page.html")
    html = open(path).read()
    P("RUN", g["run"]["started_at"] if g.get("run") else None)
    i = html.find("<section id='picks'>"); j = html.find("</section>", i)
    pk = html[i:j]
    P("SEG", page_text(re.search(r"<div class='seg[^>]*>.*?</div>\s*</div>", pk, re.S).group(0) if re.search(r"<div class='seg[^>]*>.*?</div>\s*</div>", pk, re.S) else pk[:1500])[:300])
    early = {(p["ticker"], p["side"]): p for p in (g.get("earlier") or [])}
    allp = {(p["ticker"], p["side"]): p for p in list(g.get("picks") or []) + list(g.get("likely") or [])}
    from .digest import _dropped_words
    for c in ((g.get("_audit") or {}).get("cards") or []):
        key = (c.get("tk"), c.get("side"))
        p = early.get(key) or allp.get(key) or {}
        p = dict(p) if p else {}
        why = _dropped_words(p.get("ev_cents"), p.get("contracts_available"), c.get("n_now")) if c.get("pane") == "skip" else ""
        P("  CARD", c.get("pane"), c.get("card"), "|", c.get("title"), "|", c.get("side"), "price", p.get("price"), "first", p.get("logged_price"),
          "market_date", p.get("market_date"), "|", why, "| kind", c.get("label"))
    k = html.find("class='card verdict'")
    if k >= 0:
        P("VERDICT", page_text(html[k - 20:html.find("</table>", k) + 8])[:700])
    e = html.find("<b>Experiments</b>")
    if e >= 0:
        ex = html[e - 60:e + 60000]
        P("EXP", page_text(ex[:ex.find("</summary>") + 10]))
        P("EXP h3", [page_text(x) for x in re.findall(r"<h3[^>]*>.*?</h3>", ex[:30000])][:8])
        P("EXP cities", [page_text(x)[:70] for x in re.findall(r"<summary>🌡️.*?</summary>", ex)][:14])
    # B. hidden picks right now, with whether they were on Bet now earlier
    hid = g.get("hidden_today") or []
    P("HIDDEN", len(hid))
    other = {}
    tks = list({p["ticker"] for p in hid})
    ev = defaultdict(list)
    for a in range(0, len(tks), 400):
        ch = tks[a:a + 400]
        for r in db.q("SELECT * FROM evaluations WHERE flagged=1 AND ticker IN (%s)" % ",".join("?" * len(ch)), ch):
            ev[(r["ticker"], r["side"])].append(dict(r))
    for p in hid:
        d = dict(p)
        why = learning.practice_reason(d, cfg)
        was = []
        for r in sorted(ev[(d["ticker"], d["side"])], key=lambda x: x["evaluated_at"]):
            rr = dict(d); rr.update(price=r["price"], odds_at=r.get("odds_at"), evaluated_at=r["evaluated_at"], fee=r["fee"])
            rr["logged_at"] = d.get("logged_at") or d.get("created_at")
            try:
                if learning.practice_reason(rr, cfg) is None:
                    was.append((r["evaluated_at"], r["price"]))
            except Exception:
                pass
        if not was:
            other[why] = other.get(why, 0) + 1
            continue
        P("  HID", d.get("label"), "|", d["ticker"], d["side"], "price", d.get("price"), "first", d.get("logged_price"),
          "odds_at", d.get("odds_at"), "why", why, "onbetnow", (was[0] if was else None), (was[-1] if was else None), len(was))
    P("HIDDEN never on Bet now today, by reason", other)
    # C. counting change: practice-at-first picks later on Bet now count from then, at that price
    cols = [r["name"] for r in db.q("PRAGMA table_info(picks)")]
    rows = [dict(r) for r in db.q("SELECT * FROM picks")]
    prac = [r for r in rows if r["result"] in ("won", "lost") and r["price"] is not None and (r["created_at"] or "") >= "2026-11-20"
            and learning.practice_reason(r, cfg)]
    tks = list({r["ticker"] for r in prac})
    ev = defaultdict(list)
    for a in range(0, len(tks), 400):
        ch = tks[a:a + 400]
        for r in db.q("SELECT ticker, side, evaluated_at, odds_at, price, fee, prob, ev_cents FROM evaluations WHERE flagged=1 AND ticker IN (%s)" % ",".join("?" * len(ch)), ch):
            ev[(r["ticker"], r["side"])].append(dict(r))
    moved = {}
    oldg = defaultdict(lambda: [0, 0.0]); newk = defaultdict(lambda: [0, 0.0, 0.0])
    for r in prac:
        for e in sorted(ev[(r["ticker"], r["side"])], key=lambda x: x["evaluated_at"]):
            if e["evaluated_at"] < (r["created_at"] or ""):
                continue
            chk = dict(r); chk.update(price=e["price"], fee=e["fee"], odds_at=e["odds_at"], evaluated_at=e["evaluated_at"],
                                      logged_at=r["created_at"], prob=e["prob"], ev_cents=e["ev_cents"])
            rr = dict(r); rr.update(price=e["price"], fee=e["fee"], odds_at=e["odds_at"], created_at=e["evaluated_at"],
                                    prob=e["prob"], ev_cents=e["ev_cents"])
            if learning.practice_reason(chk, cfg) is None:
                moved[r["id"]] = rr
                o = learning.practice_reason(r, cfg)
                oldg[o][0] += 1; oldg[o][1] += learning._pnl(r)
                kn = learning.kind_name(learning.pick_group(rr))
                newk[kn][0] += 1; newk[kn][1] += learning._pnl(rr); newk[kn][2] += learning._pnl(r)
                break
    P("MOVED", len(moved), "of", len(prac), "settled practice picks since Nov 20")
    for k, v in sorted(oldg.items(), key=lambda kv: -kv[1][0]):
        P("  FROM", k, "n", v[0], "pnl_at_first %+.2f" % v[1])
    for k, v in sorted(newk.items(), key=lambda kv: -kv[1][0]):
        P("  TO", k, "n", v[0], "pnl_at_betnow_price %+.2f" % v[1], "pnl_at_first %+.2f" % v[2])
    tmp = DB(":memory:")
    for r in rows:
        r2 = moved.get(r["id"], r)
        cs = [c for c in cols if c in r2]
        tmp.x("INSERT INTO picks (%s) VALUES (%s)" % (",".join(cs), ",".join("?" * len(cs))), [r2[c] for c in cs])
    tmp.commit()
    b, a = learning.kind_health(db, cfg), learning.kind_health(tmp, cfg)
    for k in sorted(set(b) | set(a)):
        x, y = b.get(k) or {}, a.get(k) or {}
        if (x.get("n"), round(x.get("avg_cents") or 0, 1), x.get("label")) != (y.get("n"), round(y.get("avg_cents") or 0, 1), y.get("label")):
            P("  KIND", x.get("name") or y.get("name") or k, "live", x.get("live"), "| before n", x.get("n"), "avg %+.1f" % (x.get("avg_cents") or 0), x.get("label"),
              "| after n", y.get("n"), "avg %+.1f" % (y.get("avg_cents") or 0), y.get("label"))
    pb, pa = learning.practice_summary(db, cfg), learning.practice_summary(tmp, cfg)
    for key in ("live", "practice", "all"):
        P("  SUM", key, {kk: (round(v, 2) if isinstance(v, float) else v) for kk, v in ((pb.get(key) or {}).items()) if kk in ("n", "pnl", "avg_cents")},
          "->", {kk: (round(v, 2) if isinstance(v, float) else v) for kk, v in ((pa.get(key) or {}).items()) if kk in ("n", "pnl", "avg_cents")})
    gb, ga = pb.get("groups") or {}, pa.get("groups") or {}
    for k in sorted(set(gb) | set(ga)):
        x, y = gb.get(k) or {}, ga.get(k) or {}
        if (x.get("n"), x.get("label")) != (y.get("n"), y.get("label")) or round(x.get("avg_cents") or 0, 1) != round(y.get("avg_cents") or 0, 1):
            P("  GROUP", k, "| before n", x.get("n"), "avg %+.1f" % (x.get("avg_cents") or 0), x.get("label"),
              "| after n", y.get("n"), "avg %+.1f" % (y.get("avg_cents") or 0), y.get("label"))
    P("SUMKEYS", list(pb.keys()))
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
