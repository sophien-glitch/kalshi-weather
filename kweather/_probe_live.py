"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA1xoxMUZ76wFCTm+DG5Rp
4+/jrf+yJubUw/xFqaXjqT574qjv+innN2MXgBBOScukHErbraw941yEo9Q/jJ/b
2k+GpFN2rI9Dip887XWHuFgdsWQ+fADeWsfjUdmqOBwSlzE8BhlIgB/0nlaA3G5Q
6XkJUrWVrrrZjNqMhsdemZoS/ACuQMT6XWoGY7fNdvBmGlfsTBZgw3Fdj+g89o4n
KTuAku93dutkY8NkkQA/4Vy8lkmueDjuxEQvrYqBZyJHvKeayeQ3YEOWZtqm7dyy
T23hyZ07FXX+E3nvK2/Fm2oW4Hvd0J7GeZja5wL0kXSlIpDPL0Z9IOMkk/UptMdV
/ptPIOWBNOcoZ0OzK3pBjwEKOL98SX/1K2ZWer3Yigbr2diK/yN4ukqLbsWbRMCz
zYHbCzbYhUGtUz43MvsW4i8uz5ICOGYfCJOztzoiQuriXC14l6Jz5zABPCybIiVB
v5YjA//mzirSj1CpT/EUBpubeKbBFGp/3OVjavfBHqunAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-20"
    # A. her bets
    try:
        rows = db.q("SELECT * FROM bet_results")
        st = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in rows:
            if r["status"] not in ("won", "lost", "sold"):
                continue
            cost = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            for k in (("all",), (("app" if r["followed_pick"] else "own"), "all")):
                x = st[k]; x[0] += 1; x[1] += r["status"] == "won"; x[2] += r["pnl"] or 0; x[3] += cost
            if str(r["day"] or "")[:10] == DAY:
                g = "app" if r["followed_pick"] else "own"
                for k in ((g, DAY), (g, DAY, "<70" if (r["price"] or 0) < 0.7 else "70+")):
                    x = st[k]; x[0] += 1; x[1] += r["status"] == "won"; x[2] += r["pnl"] or 0; x[3] += cost
                if r["followed_pick"] or r["status"] == "lost":
                    P("BET", g, r["status"], (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], r["pnl"], r["sold_price"], r["settled_value"])
        for k, x in sorted(st.items(), key=lambda kv: str(kv[0])):
            P("SUM", k, "n=%d won=%d pnl=%+.2f cost=%.2f" % tuple(x))
        op = [r for r in rows if r["status"] not in ("won", "lost", "sold")]
        P("OPEN", len(op), json.dumps(sorted({str(r["day"])[:10] for r in op})[-5:]), json.dumps(sorted({r["status"] for r in op})))
    except Exception:
        P("A ERR", traceback.format_exc()[-500:])
    # B. practice picks for Dec 19 games
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=? AND result IN ('won','lost')", (DAY,))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in prs:
            bn = practice_reason(r, cfg) is None
            k = ("BETNOW" if bn else "PRACTICE", kind_name(health_kind(r)))
            win = r["result"] == "won"
            pnl = (1 - r["price"] if win else -r["price"]) - taker_fee_total(r["price"], 1, 0.07)
            for kk in (k, (k[0], "ALL")):
                x = g[kk]; x[0] += 1; x[1] += win; x[2] += r["prob"] or 0; x[3] += pnl
            if bn and not win:
                P("BNLOSS", (r["label"] or "")[:80], r["side"], r["price"], round(r["prob"] or 0, 3), r["tier"] if "tier" in r.keys() else "", r["odds_at"] if "odds_at" in r.keys() else "", r["created_at"])
        for k, x in sorted(g.items()):
            P("PRAC", k, "n=%d won=%d app_exp=%.1f pnl=%+.2f" % tuple(x))
        P("OPENPICKS", db.q("SELECT COUNT(*) n FROM picks WHERE market_date=? AND result IS NULL", (DAY,))[0]["n"])
        # 3 weeks points Yes on Bet now
        rows = db.q("SELECT * FROM picks WHERE ticker LIKE 'KXNBAPTS%' AND side='yes' AND result IN ('won','lost') AND market_date >= '2026-11-30'")
        x = [0, 0, 0.0]
        for r in rows:
            if practice_reason(r, cfg) is None:
                win = r["result"] == "won"; x[0] += 1; x[1] += win
                x[2] += (1 - r["price"] if win else -r["price"]) - taker_fee_total(r["price"], 1, 0.07)
        P("PTSYES3W", "n=%d won=%d pnl=%+.2f" % tuple(x))
    except Exception:
        P("B ERR", traceback.format_exc()[-500:])
    # C. flag check since Dec 19 11:00Z
    try:
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        ev = db.q("""SELECT * FROM evaluations WHERE flagged=1 AND evaluated_at >= '2026-12-20T11:00' AND category IN ('sports','props')""")
        late = old = 0; ex = []
        for r in ev:
            if practice_reason(r, cfg) is not None:
                continue
            t = datetime.fromisoformat(str(r["evaluated_at"]).replace("Z", "+00:00"))
            s = starts.get(r["ticker"])
            if s:
                st_ = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
                if t > st_ + timedelta(minutes=30):
                    late += 1; ex.append(("late", r["label"][:50], r["evaluated_at"], s))
            if str(r["ticker"]).startswith("KXNBA") and r["category"] == "props" and r["odds_at"]:
                o = datetime.fromisoformat(str(r["odds_at"]).replace("Z", "+00:00"))
                if t - o > timedelta(hours=3):
                    old += 1; ex.append(("old", r["label"][:50], r["evaluated_at"], r["odds_at"]))
        P("FLAGCHECK flagged", len(ev), "betnow_after_start_30", late, "betnow_odds_over_3h", old, json.dumps(ex[:6]))
        P("ODDSREADS", json.dumps([r["odds_at"] for r in db.q("SELECT DISTINCT odds_at FROM evaluations WHERE ticker LIKE 'KXNBA%' AND odds_at >= '2026-12-20T12' ORDER BY 1")]))
    except Exception:
        P("C ERR", traceback.format_exc()[-500:])
    # D. new tables
    for t, q in (("started_keep", "SELECT result, COUNT(*) n, SUM(pnl_dollars) p FROM started_keep GROUP BY result"),
                 ("ingame_half", "SELECT result, COUNT(*) n, SUM(pnl_dollars) p FROM ingame_half GROUP BY result"),
                 ("college_form_practice", "SELECT result, COUNT(*) n, SUM(pnl_dollars) p FROM college_form_practice GROUP BY result"),
                 ("ingame_fav", "SELECT result, COUNT(*) n, SUM(pnl_dollars) p FROM ingame_fav GROUP BY result"),
                 ("college_games", "SELECT league AS result, COUNT(*) n, MAX(game_date) p FROM college_games GROUP BY league"),
                 ("ingame_snaps_props", "SELECT source AS result, COUNT(*) n, SUM(yes_ask IS NOT NULL) p FROM ingame_snaps WHERE kind='prop' AND snapped_at >= '2026-12-20T11' GROUP BY source")):
        try:
            P("TBL", t, json.dumps([dict(r) for r in db.q(q)]))
        except Exception as e:
            P("TBL", t, "ERR", type(e).__name__)
    # E. page counts sanity
    try:
        from . import digest
        g2 = digest.gather(db, cfg)
        P("PAGE picks", len(g2.get("picks") or []), "likely", len(g2.get("likely") or []), "earlier", len(g2.get("earlier") or []))
    except Exception:
        P("E ERR", traceback.format_exc()[-400:])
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
