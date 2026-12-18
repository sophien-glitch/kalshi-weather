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
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    from .fees import fee_per_contract
    from . import learning as L
    from .gameday import parse_bet

    def when(s):
        try:
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception:
            return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)

    def fee(p):
        try:
            return fee_per_contract(p, 1)
        except Exception:
            return 0.07 * p * (1 - p)

    P = print
    # ingame coverage, counts only
    try:
        P("ingame snaps by source/kind:", db.q("SELECT source, kind, COUNT(*) n, COUNT(DISTINCT ticker) m, MIN(snapped_at) a FROM ingame_snaps GROUP BY 1,2"))
        P([dict(r) for r in db.q("SELECT source, kind, COUNT(*) n, COUNT(DISTINCT ticker) m, MIN(snapped_at) a FROM ingame_snaps GROUP BY 1,2")])
    except Exception as e:
        P("ingame err", e)
    rec = db.q("SELECT ticker, label, side, created_at FROM picks WHERE category='props' ORDER BY created_at DESC LIMIT 300")
    bad = [r for r in rec if not parse_bet(r["ticker"], r["label"])]
    P("parse_bet on 300 recent prop picks: failed", len(bad), [(r["ticker"], r["label"]) for r in bad[:6]])
    okk = [parse_bet(r["ticker"], r["label"]) for r in rec[:5]]
    P("sample parsed", [(r["ticker"], r["label"], o and o.get("player"), o and o.get("date")) for r, o in zip(rec[:5], okk)])

    picks = db.q("""SELECT * FROM picks WHERE category IN ('sports','props') AND result IN ('won','lost')""")
    starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
    gstart = {}
    for t, s in starts.items():
        parts = t.split("-")
        w = when(s) if s else None
        if len(parts) > 1 and w and (parts[1] not in gstart or w < gstart[parts[1]]):
            gstart[parts[1]] = w
    B = [(0, 10), (10, 20), (20, 30), (30, 45), (45, 75)]
    agg = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0]))
    nostart = notip = noafter = 0
    kinds_n = Counter()
    sure = defaultdict(lambda: [0, 0])  # bucket -> n, price>=97 or <=3
    for p in picks:
        tk, side = p["ticker"], p["side"]
        st = when(starts.get(tk)) if starts.get(tk) else None
        if st is None:
            parts = tk.split("-")
            st = gstart.get(parts[1]) if len(parts) > 1 else None
        if st is None:
            nostart += 1
            continue
        lo_t = (st - timedelta(hours=3)).isoformat(timespec="seconds")
        hi_t = (st + timedelta(minutes=75)).isoformat(timespec="seconds")
        evs = []
        for r in db.q("""SELECT evaluated_at, side, prob, price FROM evaluations WHERE ticker=? AND evaluated_at>=?
                         AND evaluated_at<? ORDER BY evaluated_at""", (tk, lo_t[:19], hi_t[:19])):
            w = when(r["evaluated_at"])
            if w is None or r["price"] is None:
                continue
            pr = r["price"] if r["side"] == side else None
            if pr is None:
                continue
            evs.append((w, r["prob"], pr))
        pre = [e for e in evs if e[0] < st]
        post = [e for e in evs if e[0] >= st]
        if not pre:
            notip += 1
            continue
        if not post:
            noafter += 1
        _, prob, tipp = pre[-1]
        if prob is None:
            prob = p["prob"]
        if prob is None or not (0.02 <= tipp <= 0.98):
            notip += 1
            continue
        won = p["result"] == "won"
        nm = L.kind_name(L.health_kind(p))
        segs = ["all", "nba-props" if tk.startswith("KXNBA") and p["category"] == "props" else "other-than-nba-props", nm]
        kinds_n[nm] += 1
        tip_edge = prob - tipp - fee(tipp)
        tippnl = (1 - tipp if won else -tipp) - fee(tipp)
        for sg in segs:
            for k in (["tip"] + (["tip_edge"] if tip_edge >= 0.02 else [])):
                a = agg[sg][k]
                a[0] += 1; a[1] += won; a[2] += prob; a[3] += tippnl; a[4] += tippnl
        for lo, hi in B:
            hit = next((e for e in post if lo <= (e[0] - st).total_seconds() / 60 < hi), None)
            if hit is None:
                continue
            pr = hit[2]
            sb = sure["%d-%d" % (lo, hi)]
            sb[0] += 1
            sb[1] += pr >= 0.97 or pr <= 0.03
            if not (0.01 <= pr <= 0.99):
                continue
            mv = pr - tipp
            edge = prob - pr - fee(pr)
            pnl = (1 - pr if won else -pr) - fee(pr)
            keys = ["%d-%d any" % (lo, hi)]
            if edge >= 0.02:
                keys.append("%d-%d shows" % (lo, hi))
                keys.append("%d-%d shows %s" % (lo, hi, "move<=3" if abs(mv) <= 0.03 else ("cheaper>3" if mv < 0 else "dearer>3")))
                if tip_edge >= 0.02 and abs(mv) <= 0.03:
                    keys.append("%d-%d HOLDRULE(tip ok & moved<=3)" % (lo, hi))
                if tip_edge >= 0.02 and abs(mv) <= 0.06:
                    keys.append("%d-%d tip ok & moved<=6" % (lo, hi))
            for sg in segs:
                for k in keys:
                    a = agg[sg][k]
                    a[0] += 1; a[1] += won; a[2] += prob; a[3] += pnl; a[4] += tippnl
    P("settled", len(picks), "no start", nostart, "no pre-game price", notip, "no price after start", noafter)
    P("kinds:", kinds_n.most_common(30))
    P("share of picks whose side price was 97c+ or 3c- (all but decided):", dict(sure))
    for sg in sorted(agg, key=lambda s: (s != "all", s != "nba-props", s)):
        if agg[sg]["tip"][0] < 25:
            continue
        P("== seg", sg)
        for k in sorted(agg[sg]):
            n, w, e, pn, pt = agg[sg][k]
            P("  %-34s n=%4d won=%4d exp=%6.1f pnl_at_that_price=%+7.2f same_picks_at_tip=%+7.2f" % (k, n, w, e, pn, pt))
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
