"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAkuLyplv8/+LYdpDouFgl
rfsrjtb1ZyvSb399BdEzusoMhZ2uTd94eE0VQlv9P/UVDaCFWdieGj/kOuZ++Qla
bfZExNVO7fzjKhHjwLvhntpt4x1+rpcuaDu2ngCJkKpk0xN2H4t+E6F/uAOQ47Zg
C3EXlcCtKNiOt9Wky2tXsINfVpjHQs1NGjtPc7/RiQn/5C5+xFPlDxbC7rZcMI0W
4T8L3M507I24pXpzDHgUQZ+INSgOs+1/N2AKE2MqMR1UfhYUDjK5kBKW3SToch9x
dQvhu00ZSbESVMSwMrZh06nfmhMm1wBIrmPwoeF5wuSt9I7jZb8NaT88tec7+KGg
UyyJSu+kg4OegZgc9B5mbaliAfIAeFpcGivo4u7XLm81UHjvMhI2FX4rGYxd930y
7D4f4oixjkH5jCQV33JnWG9zuWi2sdSBrCe300oD4Hsl69udHpA7id5KHH7RhTku
kaKboaZOzJcgYBOrKFb9+KrcnmpOO/O/awoKGBldPKGTAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, math, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name, merge_key, _pnl
    from .fees import taker_fee_total
    from .digest import _game_day
    from . import closing
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    DAY = "2026-12-25"
    def pnl1(price, win):
        return (1 - price if win else -price) - taker_fee_total(price, 1, 0.07)
    def dt(s):
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    P("META", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    # A. her bets
    try:
        rows = db.q("SELECT * FROM bet_results")
        g = defaultdict(lambda: [0, 0, 0.0])
        for r in rows:
            d = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            st = r["status"]
            if st in ("won", "lost", "sold"):
                for k in (("all", "ever"), (who, "ever"), ("all", d), (who, d)):
                    if k[1] in ("ever", DAY, "2026-12-24", "2026-12-26"):
                        x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0
                if d == DAY:
                    P("BET", who, st, (r["label"] or "")[:70], r["side"], round(r["price"] or 0, 3), r["contracts"], "fees=%s" % r["fees"], "pnl=%+.2f" % (r["pnl"] or 0), "sold=%s" % r["sold_price"])
            elif d >= DAY:
                P("OPENBET", d, who, st, (r["label"] or "")[:60], r["side"], round(r["price"] or 0, 3), r["contracts"], "fees=%s" % r["fees"], "bid=%s" % (r["bid_now"] if "bid_now" in r.keys() else ""))
        for k, x in sorted(g.items()):
            P("SUM", k, "n=%d ahead=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-600:])
    # B. picks for Dec 25 games
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=? AND result IN ('won','lost') AND price IS NOT NULL", (DAY,))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in prs:
            why = practice_reason(r, cfg)
            k = ("BETNOW" if why is None else "PRAC", kind_name(health_kind(r)) if why is None else why)
            win = r["result"] == "won"
            for kk in (k, (k[0], "ALL")):
                x = g[kk]; x[0] += 1; x[1] += win; x[2] += float(r["prob"] or 0); x[3] += _pnl(r)
            if why is None and not win:
                P("BNLOSS", (r["label"] or "")[:80], r["side"], r["price"], "prob=%.2f" % (r["prob"] or 0))
        for k, x in sorted(g.items()):
            P("PRAC", k, "n=%d won=%d app_exp=%.1f pnl=%+.2f" % tuple(x))
        P("OPENPICKS", db.q("SELECT COUNT(*) n FROM picks WHERE market_date=? AND result IS NULL", (DAY,))[0]["n"])
    except Exception:
        P("B ERR", traceback.format_exc()[-600:])
    # C. hidden early picks (cap before 1:14 PM ET = 18:14Z)
    try:
        CUT = "2026-12-25T18:14"
        held = set()
        for r in db.q("SELECT ticker, side FROM bet_results"):
            t = str(r["ticker"] or "")
            held.add((t, r["side"])); held.add((re.sub(r"^(KX[A-Z0-9]+?)PROT-", r"\1-", t), r["side"]))
        ev = db.q("""SELECT * FROM evaluations WHERE flagged=2 AND market_date=? AND evaluated_at < ? ORDER BY run_id""", (DAY, CUT))
        byrun = defaultdict(list)
        for r in ev:
            byrun[r["run_id"]].append(r)
        top = set(); seen = {}
        for rid, rs in byrun.items():
            rs.sort(key=lambda r: (-(r["prob"] or 0), -(r["ev_cents"] or 0)))
            for r in rs[:8]:
                top.add((r["ticker"], r["side"]))
            for r in rs:
                seen.setdefault((r["ticker"], r["side"]), r)
        P("CAP runs", len(byrun))
        pk = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks WHERE market_date=?", (DAY,))}
        g = defaultdict(lambda: [0, 0, 0.0])
        for key, e in seen.items():
            p = pk.get(key)
            if p is None or practice_reason(p, cfg) is not None:
                continue
            s = closing.game_start(key[0])
            if s is None or s.astimezone(timezone.utc).isoformat() >= "2026-12-25T20:00":
                continue
            if dt(e["evaluated_at"]) >= s:
                continue
            grp = "hidden" if key not in top else "shown"
            grp += "_held" if key in held else "_notheld"
            res = p["result"]
            x = g[(grp, s.astimezone(timezone.utc).isoformat()[11:16])]; x[0] += 1; x[1] += res == "won"; x[2] += _pnl(p) if res in ("won", "lost") else 0
            x = g[(grp, "ALL")]; x[0] += 1; x[1] += res == "won"; x[2] += _pnl(p) if res in ("won", "lost") else 0
            if grp.startswith("hidden"):
                P("HIDDEN", (p["label"] or "")[:60], p["side"], p["price"], res, "%+.2f" % (_pnl(p) if res in ("won", "lost") else 0), kind_name(health_kind(p)), grp)
        for k, x in sorted(g.items()):
            P("CAPSUM", k, "n=%d won=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("C ERR", traceback.format_exc()[-800:])
    # D. page copy
    try:
        from . import digest, page_check
        os.makedirs("/tmp/pgx", exist_ok=True)
        digest.write_digest(db, cfg, "/tmp/pgx/today.html")
        h = open("/tmp/pgx/today.html").read()
        def sect(a, b):
            i = h.find(a)
            if i < 0:
                return "MISSING " + a
            j = h.find(b, i + len(a)) if b else -1
            return page_check.page_text(h[i:j if j > 0 else i + 200000])
        P("REFLECT", sect("<section id='reflect'>", "</section>")[:9000])
        P("COMEBACK", sect("Could a practice-only kind come back?", "Ideas being tested</div>"))
        P("TESTS", sect("Ideas being tested</div>", "Experiments</b>"))
        P("BETNOWKINDS", sect("<section id='record'>", "Could a practice-only kind come back?")[:14000])
        P("WORDS", page_check.text_problems(h)[:10])
    except Exception:
        P("D ERR", traceback.format_exc()[-800:])
    # E. looser cutoff backtest
    try:
        KINDS = ("NBA points Yes", "NBA points No", "NFL yards and catches No")
        starts_cache = {}
        def start_of(t):
            if t not in starts_cache:
                starts_cache[t] = closing.game_start(t)
            return starts_cache[t]
        sett = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements WHERE result IN ('yes','no')")}
        ev = db.q("""SELECT * FROM evaluations WHERE category='props' AND market_date>='2026-11-20' AND market_date<='2026-12-25'
                     AND (ticker LIKE 'KXNBAPTS%' OR ticker LIKE 'KXNFL%') AND prob>=0.65 AND ev_cents IS NOT NULL
                     AND price>=0.10 AND price<=0.97 ORDER BY evaluated_at""")
        P("LOOSE evals", len(ev))
        V = {"base": None, "gain 1c": (0.80, 1.0), "gain 0.5c": (0.80, 0.5), "gain 0c": (0.80, 0.0),
             "chance 75%": (0.75, 1.5), "chance 70%": (0.70, 1.5), "75% + 1c": (0.75, 1.0), "70% + 0.5c": (0.70, 0.5)}
        def passes(e, v):
            f = e["flagged"]
            if f in (1, 2):
                return True
            if v is None:
                return False
            sr = e["skip_reason"]
            if sr and not str(sr).lower().startswith("expected gain"):
                return False
            return (e["prob"] or 0) >= v[0] - 1e-9 and (e["ev_cents"] or -99) >= v[1] - 1e-9
        prc = {}
        done = {name: {} for name in V}
        kindcache = {}
        for e in ev:
            key = (e["ticker"], e["side"])
            if key[0] not in sett:
                continue
            if all(key in done[n] for n in V):
                continue
            if key not in kindcache:
                try:
                    kindcache[key] = kind_name(merge_key(health_kind(e)))
                except Exception:
                    kindcache[key] = "?"
            kn = kindcache[key]
            if kn not in KINDS:
                continue
            s = start_of(key[0])
            if s is None or dt(e["evaluated_at"]) >= s:
                continue
            cand = [n for n, v in V.items() if key not in done[n] and passes(e, v)]
            if not cand:
                continue
            ek = (key, e["evaluated_at"])
            if ek not in prc:
                d = dict(e); d["created_at"] = e["evaluated_at"]; d["tier"] = "likely" if e["flagged"] != 1 else "edge"
                try:
                    prc[ek] = practice_reason(d, cfg) is None
                except Exception:
                    prc[ek] = False
            if not prc[ek]:
                continue
            win = (sett[key[0]] == "yes") == (key[1] == "yes")
            for n in cand:
                done[n][key] = (kn, str(e["market_date"])[:10], float(e["price"]), win)
        MID = "2026-12-07"
        def band_ok(kn, price):
            return kn != "NBA points Yes" or (0.80 <= price < 0.90)
        res = {}
        for n in V:
            for (key, (kn, md, price, win)) in done[n].items():
                if not band_ok(kn, price):
                    continue
                part = "early" if md < MID else "late"
                for kk in ((n, kn, part), (n, "ALL", part)):
                    x = res.setdefault(kk, [0, 0, 0.0, set()]); x[0] += 1; x[1] += win; x[2] += pnl1(price, win); x[3].add(key)
        for kn in KINDS + ("ALL",):
            for part in ("early", "late"):
                b = res.get(("base", kn, part), [0, 0, 0.0, set()])
                P("LB", kn, part, "base n=%d won=%d $%+.2f" % (b[0], b[1], b[2]))
                for n in V:
                    if n == "base":
                        continue
                    x = res.get((n, kn, part), [0, 0, 0.0, set()])
                    added = x[3] - b[3]
                    ad = [done[n][k] for k in added]
                    apnl = sum(pnl1(p, w) for (_, _, p, w) in ad); avar = sum(p * (1 - p) for (_, _, p, w) in ad)
                    P("LV", kn, part, n, "n=%d $%+.2f | added n=%d won=%d $%+.2f z=%+.2f avgprice=%.2f" % (
                        x[0], x[2], len(ad), sum(w for *_, w in ad), apnl, apnl / math.sqrt(avar) if avar else 0,
                        sum(p for _, _, p, _ in ad) / len(ad) if ad else 0))
        # actual picks check
        pk = db.q("SELECT * FROM picks WHERE category='props' AND result IN ('won','lost') AND market_date>='2026-11-20' AND market_date<='2026-12-25'")
        chk = defaultdict(lambda: [0, 0.0])
        for r in pk:
            try:
                kn = kind_name(merge_key(health_kind(r)))
            except Exception:
                continue
            if kn in KINDS and practice_reason(r, cfg) is None and band_ok(kn, float(r["price"] or 0)):
                part = "early" if str(r["market_date"])[:10] < MID else "late"
                x = chk[(kn, part)]; x[0] += 1; x[1] += _pnl(r)
        for k, x in sorted(chk.items()):
            P("PICKSCHK", k, "n=%d $%+.2f" % tuple(x))
    except Exception:
        P("E ERR", traceback.format_exc()[-1200:])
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
