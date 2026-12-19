"""TEMP probe (deleted after): encrypted with a one-time public key, so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA5iwnDlCC+bM2t7kqTHl2
ctd0H01C9IY67nzTp7dxOm0PhTUVPpx16qKOoeXAOyT1LBpKSTM86F2BZbiE+yrm
6v0jSrTveebnRr0R2uIAw5Em2mwUfwxHAuPNt/d+1A0/6FC+WCvmSUSRkn6uqukg
mHZJeeL71yiyjl3hRQB8MPJDj+NpPI8dH0vl+DXA97S+cGIYEtLh9YZ2FVQevShx
xDE2Irqfy0gyGSz+g27I1VroB3I2kzoLCceSZier55pG9MVo+0k/w/wtnTF0tPjb
qO2ZRb7VawtEfcO+lEOyWn0qIms5wlaGK5GDot4jYBymHcsHkpd0fquA0lLzvaxO
Sj9fp+0NP8ydiF5BD07RNcvJDWx78in5DOOGRpi9YEe3ALkrprZ5eHmyKPcvofm3
Qz2a2djGnYL57DBe7RQ+8yUUqBcKxwIcKboDEIpuL14M3terIUg4cSsrjXYOgdSY
8R+aNey8MXNaazlXx4u0e/ttRdg46N00FmLrm8HnphTBAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import re, json
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    # ===== A. Record's Ideas being tested, as the page shows it now
    try:
        from . import digest
        g = digest.gather(db, cfg)
        rows = []
        for name, fn in digest._test_cards():
            try:
                html = fn(g, cfg)
            except Exception as e:
                html = ""
                P("A card err", name, type(e).__name__)
            if not html:
                continue
            m = re.match(r"<div class='lbl'>(.*?)</div>", html)
            title = re.sub(r",? practice only$", "", m.group(1)) if m else name
            try:
                line = digest._practice_headline(name, g)
            except Exception:
                line = ""
            due = digest.VERDICT_DAYS.get(name)
            rows.append((digest._month_day_key(due), name, title, due, line))
        rows.sort(key=lambda x: x[0])
        for _, name, title, due, line in rows:
            P("A|%s|%s|%s|%s" % (name, title, due, line))
        P("A ingame_fav card:", digest.render_ingame_fav_practice(g, cfg))
    except Exception:
        import traceback
        P("A ERR", traceback.format_exc()[-600:])
    # ===== B. College recent form vs Kalshi's pregame price
    try:
        from .gameday import parse_bet, find_game, board_games, GROUPS
        from .college_form import form
        from .fees import taker_fee_total
        n = db.q("SELECT league, COUNT(*) n, MIN(game_date) a, MAX(game_date) b FROM college_games GROUP BY league")
        P("B college_games", json.dumps([dict(r) for r in n]))
        res = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements WHERE ticker LIKE 'KXNCAAMBGAME%' OR ticker LIKE 'KXNCAAWBGAME%'")}
        lab = {}
        for r in db.q("SELECT ticker, label FROM market_snapshots WHERE series IN ('KXNCAAMBGAME','KXNCAAWBGAME') GROUP BY ticker"):
            if res.get(r["ticker"]) in ("yes", "no"):
                lab[r["ticker"]] = r["label"]
        P("B settled markets", len(lab))
        # boards rebuilt from saved finals: same shape board_games gives, names only
        games_by = defaultdict(list)
        for r in db.q("SELECT * FROM college_games"):
            games_by[(r["league"], r["game_date"])].append(r)
        def when(s):
            try:
                t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return None
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        from .sports import team_matches, _norm
        def is_team(label, name):
            return bool(label and name and (_norm(label) == _norm(name) or team_matches(label, name)))
        sides = []
        skip = Counter()
        for tk, label in lab.items():
            series = tk.split("-")[0]
            info = parse_bet(tk, label)
            if not info or info.get("kind") != "winner":
                skip["parse"] += 1; continue
            day = info["date"].isoformat()
            cands = []
            for d in (day, (info["date"] - timedelta(days=1)).isoformat(), (info["date"] + timedelta(days=1)).isoformat()):
                for r in games_by.get((series, d), []):
                    mine = [s for s in ("home", "away") if is_team(info["team"], r[s + "_name"])]
                    if len(mine) == 1:
                        cands.append((r, mine[0]))
            if len(cands) != 1:
                skip["match %d" % min(len(cands), 2)] += 1; continue
            r, mine = cands[0]
            other = "away" if mine == "home" else "home"
            gd = r["game_date"]
            # last price saved before game day began (pregame)
            s = db.q("""SELECT yes_ask, fetched_at FROM market_snapshots WHERE ticker=? AND fetched_at < ?
                        ORDER BY fetched_at DESC LIMIT 1""", (tk, gd + "T16:00:00+00:00"))
            if not s or s[0]["yes_ask"] is None:
                skip["no price"] += 1; continue
            ask = float(s[0]["yes_ask"])
            if not (0.03 <= ask <= 0.97):
                skip["price edge"] += 1; continue
            fm = form(db, series, r[mine + "_id"], gd)
            fo = form(db, series, r[other + "_id"], gd)
            if fm["games"] < 5 or fo["games"] < 5:
                skip["short history"] += 1; continue
            sides.append({"series": series, "ask": ask, "won": res[tk] == "yes", "home": mine == "home",
                          "wr": fm["wins"] / fm["games"] - fo["wins"] / fo["games"],
                          "mg": fm["margin"] - fo["margin"], "fee": taker_fee_total(ask, 1, 0.07)})
        P("B sides", len(sides), "skips", json.dumps(skip))
        def agg(name, xs):
            if not xs:
                P("  %-44s n=0" % name); return
            k = len(xs); w = sum(x["won"] for x in xs)
            pnl = sum((1 - x["ask"] if x["won"] else -x["ask"]) - x["fee"] for x in xs)
            P("  %-44s n=%4d won=%4d price_exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, k, w, sum(x["ask"] for x in xs), pnl, 100 * pnl / k))
        agg("all sides at the price", sides)
        for lo, hi in ((10, 99), (5, 10), (0, 5), (-5, 0), (-10, -5), (-99, -10)):
            agg("margin edge %+d to %+d pts (last 10)" % (lo, hi), [x for x in sides if lo <= x["mg"] < hi])
        for lo, hi in ((0.3, 2), (0.1, 0.3), (-0.1, 0.1), (-0.3, -0.1), (-2, -0.3)):
            agg("win-rate edge %+.1f to %+.1f" % (lo, hi), [x for x in sides if lo <= x["wr"] < hi])
        for band, lo, hi in (("under 35c", 0, 0.35), ("35-65c", 0.35, 0.65), ("65c+", 0.65, 1)):
            S = [x for x in sides if lo <= x["ask"] < hi]
            agg(band + ", better form by 8+ pts", [x for x in S if x["mg"] >= 8])
            agg(band + ", worse form by 8+ pts", [x for x in S if x["mg"] <= -8])
        for se in ("KXNCAAMBGAME", "KXNCAAWBGAME"):
            agg(se + " better form by 8+ pts", [x for x in sides if x["series"] == se and x["mg"] >= 8])
        # does form add anything beyond the price? residual by margin edge
        import statistics
        for lo, hi in ((5, 99), (-5, 5), (-99, -5)):
            S = [x for x in sides if lo <= x["mg"] < hi]
            if S:
                P("  residual won-minus-price %+d..%+d: %+.3f per side on %d" % (lo, hi, statistics.mean(x["won"] - x["ask"] for x in S), len(S)))
    except Exception:
        import traceback
        P("B ERR", traceback.format_exc()[-800:])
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
