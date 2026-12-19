"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoo6OF1BgYiM5wkxlJtW/
eKeV2GiIT1/Ejg1xZY2RfJnuEXQe8x2d5hBrTKU0kRf2Nl8E6YXgenWSNZc1tnLC
CM0RLxPQsFm6zBdegSxr110jkrpuj64p+dO0eo7QnQn6yAmYrK+/N0v2pH11WuGY
GfzYIvAFSeF/EYHpRPs5HFfgw+FalzNbP/Z1lF0+7l0dpNa/ylTTDsZWFp4OFLXc
DKKa9BbttnAIFpwa20AqvtAITR7l9h1VW1napL+NRVzffKitJinXSdWz9bSvtV31
zn5X0/DdZNSbU4XKFbL31xhNNj+r4KdtxsFTMYVE7bI/1ze2LZMX/qVDmhpdTRWm
goSMxL2UTcNMKyvUDb7oma2eIN4HKhW0UZyQoYX5a241nxe/THZG04JepzIhmoaI
Yj6cxTcdfZJgRtSPLykQWcNCkz3d5JJLjs+RLsiLKEX4mW7XPXlBchJ3Q0a7BgIT
9zhKxl4ySv4fXFTjCaZhHArQbmMw6GFvHS/W86bQe2inAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json, re
    from collections import Counter, defaultdict
    from datetime import datetime, timedelta, timezone
    from . import learning as L
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def gd(t):
        m = re.search(r"-(\d\d)([A-Z]{3})(\d\d)", str(t or ""))
        return m.group(0) if m else "?"
    rows = db.q("SELECT * FROM bet_results")
    fin = [r for r in rows if r["status"] in ("won", "lost", "sold")]
    for f, nm in ((1, "APP"), (0, "OWN")):
        ss = [r for r in fin if gd(r["ticker"]) == "-26DEC18" and (r["followed_pick"] or 0) == f]
        for band, cond in (("all", lambda r: True), ("<70", lambda r: (r["price"] or 0) < 0.7), ("70+", lambda r: (r["price"] or 0) >= 0.7)):
            t = [r for r in ss if cond(r)]
            P("G18", nm, band, "n=%d won=%d lost=%d sold=%d pnl=%.2f paid=%.2f" % (len(t), sum(r["status"]=="won" for r in t), sum(r["status"]=="lost" for r in t), sum(r["status"]=="sold" for r in t), sum(r["pnl"] or 0 for r in t), sum((r["price"] or 0)*(r["contracts"] or 0)+(r["fees"] or 0) for r in t)))
        P("G18", nm, "kinds", json.dumps(Counter(str(r["ticker"]).split("-")[0] for r in ss)))
        for r in ss:
            if r["status"] != "won":
                P("G18LOSS", nm, r["ticker"], r["label"], r["side"], r["price"], r["contracts"], r["fees"], r["status"], r["pnl"], r["settled_value"], r["sold_price"])
        if f == 1:
            for r in ss:
                if r["status"] == "won":
                    P("G18WIN", nm, r["ticker"], r["side"], r["price"], r["contracts"], r["pnl"])
    op = [r for r in rows if r["status"] not in ("won", "lost", "sold")]
    P("OPEN", json.dumps(Counter((gd(r["ticker"]), r["status"], r["followed_pick"]) for r in op).most_common(12)))
    new = [r for r in fin if str(r["graded_at"] or "") >= "2026-12-18T11:20"]
    P("NEWGRADED n=%d pnl=%.2f days=%s" % (len(new), sum(r["pnl"] or 0 for r in new), json.dumps(Counter(gd(r["ticker"]) for r in new))))
    P("ALLNOW n=%d pnl=%.2f" % (len(fin), sum(r["pnl"] or 0 for r in fin)))
    app = [r for r in fin if r["followed_pick"]]
    P("APPALL n=%d pnl=%.2f" % (len(app), sum(r["pnl"] or 0 for r in app)))
    # practice picks, Dec 18 game day
    pk = db.q("SELECT * FROM picks WHERE market_date = '2026-12-18'")
    g = defaultdict(list)
    for r in pk:
        pr = L.practice_reason(r, cfg)
        t = r["tier"] if "tier" in r.keys() else None
        side = "BETNOW" if pr is None else "PRACTICE"
        try:
            kn = L.kind_name(L.health_kind(r))
        except Exception:
            kn = r["category"]
        g[(side, "all")].append(r)
        g[(side, kn)].append(r)
        if t == "smaller":
            g[(side, "thin-day")].append(r)
    for k in sorted(g):
        rs = g[k]
        done = [r for r in rs if r["result"] in ("won", "lost", "void")]
        pnl = sum((r["pnl_dollars"] or 0) / (r["stake"] or 1) for r in done)
        exp = sum(r["prob"] or 0 for r in done if r["result"] != "void")
        P("PK18", k[0], k[1], "n=%d won=%d exp=%.1f pnl=%.2f open=%d" % (len(done), sum(r["result"]=="won" for r in done), exp, pnl, len(rs)-len(done)))
    for r in pk:
        if L.practice_reason(r, cfg) is None and r["result"] == "lost":
            oa = r["odds_at"] if "odds_at" in r.keys() else None
            P("BNLOSS", r["ticker"], r["label"][:70], r["side"], "price", r["price"], "prob", round(r["prob"] or 0, 3), "ev", round(r["ev_cents"] or 0, 1), "tier", r["tier"], "created", r["created_at"], "odds", oa, "sv", r["settled_value"])
    # 3 weeks Bet now by kind
    pk3 = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND market_date >= '2026-11-28'")
    k3 = defaultdict(list)
    for r in pk3:
        if L.practice_reason(r, cfg) is None:
            k3[L.kind_name(L.health_kind(r))].append(r)
            t = r["tier"] if "tier" in r.keys() else None
            if t == "smaller":
                ev = float(r["ev_cents"] or 0)
                k3["thin|ev" + ("<2" if ev < 2 else "2-4" if ev < 4 else "4+")].append(r)
                k3["thin|all"].append(r)
    for k in sorted(k3):
        st = L.stats(k3[k])
        P("K3W", k, "n=%d won=%d exp=%.1f pnl=%.2f avg=%.2f" % (st["n"], st["won"], sum(float(r["prob"] or 0) for r in k3[k]), st["pnl"], st["avg_cents"]))
    # started keep
    try:
        sk = db.q("SELECT * FROM started_keep")
        P("SK n=%d" % len(sk))
        for r in sk:
            P("SKROW", r["ticker"], r["side"], r["mins_in"], r["tip_price"], r["price"], round(r["prob"] or 0, 3), r["result"], r["pnl_dollars"], r["logged_at"])
    except Exception as e:
        P("SKERR", e)
    # in-game snaps since fix
    try:
        sn = db.q("SELECT source, kind, COUNT(*) n, COUNT(DISTINCT ticker) m, SUM(yes_ask IS NOT NULL) priced FROM ingame_snaps WHERE snapped_at >= '2026-12-18T12:30' GROUP BY 1,2")
        P("SNAPS", json.dumps([dict(r) for r in sn]))
    except Exception as e:
        P("SNAPERR", e)
    # alerts
    try:
        al = db.q("SELECT ticker, side, sent_at FROM alert_sent WHERE sent_at >= '2026-12-18' ORDER BY sent_at")
        P("ALERTS n=%d hours=%s" % (len(al), json.dumps(Counter(str(r["sent_at"])[:13] for r in al))))
        P("ALERTKINDS", json.dumps(Counter(str(r["ticker"]).split("-")[0]+"|"+r["side"] for r in al)))
    except Exception as e:
        P("ALERTERR", e)
    # flagged picks after start / stale odds in runs since Dec 18 11Z
    runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-18T11:00' AND kind='update'")
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    from .started_keep import start_of
    bad_start, bad_odds, nflag = [], [], 0
    for ru in runs:
        now = datetime.fromisoformat(ru["started_at"].replace("Z", "+00:00"))
        for e in db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=1 AND category IN ('sports','props')", (ru["id"],)):
            nflag += 1
            st = start_of(e["ticker"], starts)
            if st and st <= now:
                bad_start.append((ru["started_at"], e["ticker"]))
            if e["odds_at"] and str(e["ticker"]).startswith("KXNBA"):
                try:
                    oa = datetime.fromisoformat(str(e["odds_at"]).replace("Z", "+00:00"))
                    if oa.tzinfo is None:
                        oa = oa.replace(tzinfo=timezone.utc)
                    if (now - oa).total_seconds() > 3 * 3600 and L.practice_reason(e, cfg) is None:
                        bad_odds.append((ru["started_at"], e["ticker"]))
                except Exception:
                    pass
    P("FLAGCHECK runs=%d flagged=%d after_start=%d stale_odds_betnow=%d" % (len(runs), nflag, len(bad_start), len(bad_odds)), bad_start[:5], bad_odds[:5])
    # combos due Dec 19
    from . import sure5, combo_log
    s5 = sure5.stats(db)
    s5.pop("today", None)
    P("SURE5", json.dumps(s5, default=str))
    for r in db.q("SELECT day, result, price, fee, pnl_dollars, singles_won, singles_pnl, singles_cost FROM sure5_practice ORDER BY day"):
        P("S5ROW", json.dumps(dict(r)))
    P("BUILT", json.dumps(combo_log.stats(db), default=str))
    cp = db.q("SELECT result, COUNT(*) n, SUM(pnl_dollars) p, SUM(stake) s FROM picks WHERE category='combo' GROUP BY 1")
    P("COMBOPICKS", json.dumps([dict(r) for r in cp]))
    # other tests
    from . import reb_yes, threes_one, ingame_fav
    P("REBYES", json.dumps(reb_yes.stats(db)), "THREES1", json.dumps(threes_one.stats(db)), "FAV", json.dumps(ingame_fav.stats(db), default=str)[:600])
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
