"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAnVK82ZXOo/MWo4QY6m/f
sPd1pvOgNkxECfoUhTVcuWUaD1KmeG/okOPEiCKeNNGmQ0/QwXbfeoTQ4JeevrV5
tep3MlUxMEIiVXi6tx82D8wQCFVP+e+U6aXtsGxacNC0VyttpOLlB7LXCZyns6IC
ruAoJ4AKi9jXYbC+b6G0MRUiPtdLp5xi32psyHX2i2UBzg8iOalytdVhgToK3ThF
c8gGy9braNCfcSyZWOISNZA1J5aylyzTRg9Kws/W2MyWGt0G5q7c52a8aKe/LJ2U
EydDV6Eiyk836uDO0dICZxsv7wGFJEJj7FeFeoFo4pvpk3AxXJe6gXV7zDyaNDT7
Q6d91jA2unIK0EG0EuKGgOoJfJTKwy9JD6ibNsjlECxROZU6DiaEiHNvnE4wbvA6
rPZMWF4/9WQYYs44+rlJtYzc5WB0HaibAv0FsKoGsUBgLCj3VQimiIf6EneSoL5u
RjOK2xiuo6d7+gKftjK8Qsov2OsSsAl+T9o72dFl5Q8tAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, json, traceback
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    from . import closing
    from .learning import practice_reason, on_bet_now, health_kind, kind_name, _pnl, _cost
    from .closing import _eastern_date, _when
    from .home_away import where
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    try:
        closing.use_db(db)
    except Exception:
        P("use_db failed")
    def agg(rows):
        n = len(rows); won = sum(r["result"] == "won" for r in rows)
        exp = sum(_cost(r) for r in rows); var = sum(_cost(r) * (1 - _cost(r)) for r in rows)
        pnl = sum(_pnl(r) for r in rows)
        z = (won - exp) / math.sqrt(var) if var > 0 else 0
        return "n=%d won=%d exp=%.1f pnl=%+.2f c=%+.1f z=%+.2f" % (n, won, exp, pnl, (pnl / n * 100 if n else 0), z)
    fin = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND market_date >= '2026-11-20'")
    # A. NBA No props 12h+ early
    try:
        EARLY = "NBA No props shown 12+ hours before tip-off"
        rows = [r for r in fin if practice_reason(r, cfg) == EARLY]
        last = [r for r in rows if "2026-12-18" <= str(r["market_date"])[:10] <= "2026-12-24"]
        prev = [r for r in rows if "2026-12-04" <= str(r["market_date"])[:10] <= "2026-12-17"]
        P("A ALL", agg(rows)); P("A LAST7 Dec18-24", agg(last)); P("A PREV14 Dec4-17", agg(prev))
        def band(p):
            return "<70" if p < .7 else "70-80" if p < .8 else "80-90" if p < .9 else "90+"
        def hrs(r):
            s = closing.game_start(r["ticker"]); c = _when(r["created_at"])
            if not s or not c: return "?"
            h = (s - c).total_seconds() / 3600
            return "12-18h" if h < 18 else "18-24h" if h < 24 else "24h+"
        def line(r):
            try: return int(str(r["ticker"]).rsplit("-", 1)[1])
            except Exception: return -1
        for name, fn in (("stat", lambda r: str(r["ticker"]).split("-")[0]), ("price", lambda r: band(r["price"])),
                         ("where", lambda r: where(r["ticker"])), ("hours", hrs), ("day", lambda r: str(r["market_date"])[:10]),
                         ("line", lambda r: "small<=4" if line(r) <= 4 else "mid5-15" if line(r) <= 15 else "big20+")):
            for per, rs in (("last", last), ("prev", prev)):
                g = defaultdict(list)
                for r in rs: g[fn(r)].append(r)
                for k in sorted(g, key=str):
                    P("A", name, per, k, agg(g[k]))
        # players in last 7: losses by player
        lp = Counter(); lpp = defaultdict(float)
        for r in last:
            pl = str(r["ticker"]).split("-")[2] if len(str(r["ticker"]).split("-")) > 2 else "?"
            if r["result"] == "lost":
                lp[pl] += 1
            lpp[pl] += _pnl(r)
        P("A LOSSPLAYERS", lp.most_common(10))
        P("A WORSTPLAYERS", sorted(((round(v, 2), k) for k, v in lpp.items()))[:10])
        # minutes: for losses vs wins in last 7, player's minutes that game vs his prior avg
        from .new_sources import prop_key, _series_stats
        ss = _series_stats(cfg)
        def mins(r):
            key = prop_key(r["ticker"], r["label"], ss)
            if not key: return None
            day = str(r["market_date"])[:10]
            g = db.q("SELECT game_date, minutes, played FROM player_games WHERE league='NBA' AND norm=? ORDER BY game_date", (key[0],))
            cur = [x for x in g if str(x["game_date"])[:10] == day]
            pri = [x["minutes"] for x in g if str(x["game_date"])[:10] < day and x["played"] and x["minutes"]][-10:]
            if not cur or not pri or cur[0]["minutes"] is None: return None
            return cur[0]["minutes"] - sum(pri) / len(pri)
        for per, rs in (("last", last), ("prev", prev)):
            for res in ("won", "lost"):
                d = [m for m in (mins(r) for r in rs if r["result"] == res) if m is not None]
                more5 = sum(1 for m in d if m >= 5)
                P("A MINUTES", per, res, "n=%d avgdiff=%+.1f more5=%d" % (len(d), (sum(d) / len(d) if d else 0), more5))
        # late news: teammate listed out after pick shown, before game? use reason text at pick vs injury report later
        late = 0; tot = 0
        for r in last:
            if r["result"] != "lost": continue
            tot += 1
            team = None
            try:
                key = prop_key(r["ticker"], r["label"], ss)
                tm = db.q("SELECT team_name FROM player_games WHERE league='NBA' AND norm=? ORDER BY game_date DESC LIMIT 1", (key[0],))
                team = tm[0]["team_name"] if tm else None
            except Exception:
                pass
            if not team: continue
            s = closing.game_start(r["ticker"])
            outs = db.q("SELECT DISTINCT norm, MIN(fetched_at) f FROM injury_reports WHERE league='NBA' AND team_name=? AND status IN ('Out','out','OUT') AND fetched_at>? AND fetched_at<? GROUP BY norm",
                        (team, str(r["created_at"]), s.isoformat() if s else "9999"))
            new = [o for o in outs if not db.q("SELECT 1 FROM injury_reports WHERE league='NBA' AND norm=? AND status IN ('Out','out','OUT') AND fetched_at<=?", (o["norm"], str(r["created_at"])))]
            if new: late += 1
        P("A LATENEWS losses with a teammate newly listed out after pick shown", late, "of", tot)
    except Exception:
        P("A ERR", traceback.format_exc()[-900:])
    # B. slow kinds
    try:
        g = defaultdict(list)
        for r in fin:
            k = kind_name(health_kind(r))
            if r["category"] in ("sports", "combo"):
                g[(k, "betnow" if practice_reason(r, cfg) is None else "prac")].append(r)
        for k in sorted(g, key=str):
            rs = g[k]
            first = min(str(r["market_date"])[:10] for r in rs)
            days = sorted({str(r["market_date"])[:10] for r in rs})
            last14 = [r for r in rs if str(r["market_date"])[:10] >= "2026-12-11"]
            P("B", k, agg(rs), "first=%s days=%d last14=%d" % (first, len(days), len(last14)))
        gw = [r for r in fin if r["category"] == "sports"]
        P("B POOL all game winners", agg(gw))
        P("B POOL betnow-only winners", agg([r for r in gw if practice_reason(r, cfg) is None]))
        P("B POOL winners no NBA/men's college", agg([r for r in gw if not str(r["ticker"]).startswith(("KXNBAGAME", "KXNCAAMBGAME"))]))
        per = defaultdict(list)
        for r in gw:
            per[str(r["ticker"]).split("-")[0]].append(r)
        for k, rs in sorted(per.items()):
            P("B SERIES", k, agg(rs))
        # price bands pooled
        pb = defaultdict(list)
        for r in gw:
            p = r["price"]; pb["<40" if p < .4 else "40-60" if p < .6 else "60-80" if p < .8 else "80+"].append(r)
        for k in sorted(pb): P("B POOLBAND", k, agg(pb[k]))
    except Exception:
        P("B ERR", traceback.format_exc()[-900:])
    # C. rebounds Yes
    try:
        reb = [r for r in fin if str(r["ticker"]).startswith("KXNBAREB-") and r["side"] == "yes"]
        for lab, a, b in (("Nov20-Dec3", "2026-11-20", "2026-12-03"), ("Dec4-24", "2026-12-04", "2026-12-24"), ("Dec18-24", "2026-12-18", "2026-12-24")):
            rs = [r for r in reb if a <= str(r["market_date"])[:10] <= b]
            days = len({str(r["market_date"])[:10] for r in rs}) or 1
            bn = [r for r in rs if on_bet_now(r, cfg)]
            P("C", lab, "all", agg(rs), "perday=%.1f avgprice=%.0f" % (len(rs) / days, sum(r["price"] for r in rs) / max(1, len(rs)) * 100))
            P("C", lab, "betnow", agg(bn), "perday=%.1f avgprice=%.0f" % (len(bn) / days, sum(r["price"] for r in bn) / max(1, len(bn)) * 100))
            why = Counter(practice_reason(r, cfg) or "BET NOW" for r in rs)
            P("C", lab, "why", why.most_common(8))
            bb = defaultdict(list)
            for r in bn:
                p = r["price"]; bb["<70" if p < .7 else "70-80" if p < .8 else "80-86" if p < .86 else "86-93" if p < .93 else "93+"].append(r)
            for k in sorted(bb): P("C", lab, "betnow band", k, agg(bb[k]))
    except Exception:
        P("C ERR", traceback.format_exc()[-900:])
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
