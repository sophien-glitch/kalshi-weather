"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvsbLqMB06fFxEQnD72f8
rQgVN33wBa8NSKTvZ2wfsl5ojfhwOAHsHN4N6POLVEveNQsczgZDwN9tetYQs2h4
xi1YhD28DPy+0OPomKTzqbAZaLXKQDKKy8suHRPpPaXfL/OjoG+8Waq1GCDGhRs+
qBsuvhsOKII8mqrsU3WKp/jTbiZseimLIpmqP3iXS4DzxK1m56kAP3WjqZvzdZKt
p/z7OLcZXO63U5RdoUUdnZGx91ATxF1ET4UFjDuzUgRZCSJbBovdIZ/gughWH1l+
UM9yoPsxanVIiO0QfO0De/Nt0QkX6AazV6OZ8egDifZfrI9vaD8Q79KWGVGAjq89
SCTxDXtyRoS/1OL1wVK5gfmrG7+oNztEggG7LtwMTXhMJnKgm3Zfl+seccmkg81M
NmK49ZVNRtSbQE/DUyhDpBhlVKJTFvVkGqh28wGdth3o0PD5m0zUh5GtzzpOK0x5
JZgQ6K1sUpvBcgGMlpsHZVWut6fTKg/oAmF5+77w48ovAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, re, os, tempfile, traceback, html
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .learning import practice_reason, health_kind, kind_name, _pnl
    from .digest import _game_day, _series_label, is_hidden, write_digest
    from . import closing
    from .betnow import max_price_cents
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    DAY = "2026-12-31"
    try: closing.use_db(db)
    except Exception: pass
    def ts(s):
        if not s: return None
        try:
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except ValueError:
            return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
    P("LASTRUN", db.q("SELECT MAX(started_at) m FROM runs")[0]["m"], "BETS_UPDATED", [dict(r) for r in db.q("SELECT * FROM bet_meta")])
    picks = {}
    for r in db.q("SELECT * FROM picks WHERE market_date >= '2026-12-30'"):
        picks[(r["ticker"], r["side"])] = r
    # A. her bets
    try:
        rows = db.q("SELECT * FROM bet_results")
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in rows:
            d = _game_day(r)
            who = "app" if r["followed_pick"] else "own"
            st = r["status"]
            keys = r.keys()
            series = str(r["ticker"] or "").split("-")[0]
            kind = ("combo" if ("kind" in keys and r["kind"] == "combo") else _series_label(series, cfg))
            bt = ts(r["bought_at"]) if "bought_at" in keys else None
            s0 = starts.get(r["ticker"])
            when = "?" if not bt or not s0 else ("before" if bt < s0 else "during")
            paid = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            if st in ("won", "lost", "sold"):
                ks = [("all", "ever"), (who, "ever")]
                if d == DAY:
                    ks += [("all", DAY), (who, DAY), ("kind:" + kind, DAY), ("when:" + when, DAY), ("kindwho:" + kind + "|" + who, DAY)]
                for k in ks:
                    x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0; x[3] += paid
                if d == DAY:
                    pk = picks.get((r["ticker"], r["side"]))
                    mp = max_price_cents(pk["prob"], cfg) if pk is not None and pk["prob"] is not None else None
                    P("BET", who, st, when, kind, (r["label"] or "")[:80], r["side"], "price=%s" % r["price"], "n=%s" % r["contracts"], "fees=%s" % r["fees"],
                      "pnl=%+.2f" % (r["pnl"] or 0), "sold=%s" % r["sold_price"], "bought=%s" % (r["bought_at"] if "bought_at" in keys else ""),
                      "start=%s" % s0, "maxp=%s" % mp, "app_price=%s" % (r["app_price"] if "app_price" in keys else ""), "ticker=%s" % r["ticker"], "at=%s" % (r["at"] if "at" in keys else ""))
            elif d in (DAY, "2027-01-01"):
                P("OPENBET", d, who, st, (r["label"] or "")[:70], r["side"], r["price"], r["contracts"], r["ticker"])
        for k, x in sorted(g.items()):
            P("SUM", k, "n=%d ahead=%d pnl=%+.2f paid=%.2f" % tuple(x))
    except Exception:
        P("A ERR", traceback.format_exc()[-900:])
    # B. losers: minutes vs average and injury news
    try:
        from .new_sources import prop_key, _series_stats
        ss = _series_stats(cfg)
        for r in db.q("SELECT * FROM bet_results WHERE status IN ('lost','won') AND ticker LIKE 'KXNBA%'"):
            if _game_day(r) != DAY or (r["pnl"] or 0) >= 0: continue
            key = prop_key(r["ticker"], r["label"], ss)
            if not key: P("LOSSNOKEY", r["label"]); continue
            gm = db.q("SELECT game_date, minutes, played, stats, team_name FROM player_games WHERE league='NBA' AND norm=? ORDER BY game_date", (key[0],))
            cur = [x for x in gm if str(x["game_date"])[:10] == DAY]
            pri = [x["minutes"] for x in gm if str(x["game_date"])[:10] < DAY and x["played"] and x["minutes"]][-10:]
            team = cur[0]["team_name"] if cur else (gm[-1]["team_name"] if gm else None)
            bt = ts(r["bought_at"]); s0 = starts.get(r["ticker"])
            outs = []
            if team and bt and s0:
                outs = [dict(o) for o in db.q("SELECT norm, status, MIN(fetched_at) f FROM injury_reports WHERE league='NBA' AND team_name=? AND fetched_at>? AND fetched_at<? AND status IN ('Out','Doubtful','out','OUT') GROUP BY norm, status", (team, bt.isoformat(), s0.isoformat()))]
                outs = [o for o in outs if not db.q("SELECT 1 FROM injury_reports WHERE league='NBA' AND norm=? AND status IN ('Out','Doubtful','out','OUT') AND fetched_at<=?", (o["norm"], bt.isoformat()))]
            P("LOSSWHY", (r["label"] or "")[:70], r["side"], "min=%s" % (cur[0]["minutes"] if cur else None),
              "avg10=%.1f" % (sum(pri) / len(pri) if pri else -1), "stats=%s" % ((cur[0]["stats"] or "")[:200] if cur else ""), "newouts=%s" % outs[:5])
    except Exception:
        P("B ERR", traceback.format_exc()[-900:])
    # C. practice picks for Dec 31 games
    try:
        prs = db.q("SELECT * FROM picks WHERE market_date=? AND result IN ('won','lost') AND price IS NOT NULL", (DAY,))
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in prs:
            why = practice_reason(r, cfg)
            k = ("BETNOW" if why is None else "PRAC", kind_name(health_kind(r)) if why is None else why)
            win = r["result"] == "won"
            for kk in (k, (k[0], "ALL")):
                x = g[kk]; x[0] += 1; x[1] += win; x[2] += float(r["price"]) + float(r["fee"] or 0); x[3] += _pnl(r)
        for k, x in sorted(g.items()):
            P("PRAC", k, "n=%d won=%d price_exp=%.1f pnl=%+.2f" % tuple(x))
        P("OPENPICKS", db.q("SELECT COUNT(*) n FROM picks WHERE market_date=? AND result IS NULL", (DAY,))[0]["n"])
    except Exception:
        P("C ERR", traceback.format_exc()[-600:])
    # D. the 12:16 PM ET Bet now list (run at ~17:15Z) and what the cap hid
    try:
        rr = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-31T17:10' AND started_at < '2026-12-31T17:40' ORDER BY id")
        P("RUN1216", [dict(x) for x in rr])
        if rr:
            rid, rt = rr[0]["id"], ts(rr[0]["started_at"])
            bought = {}
            for b in db.q("SELECT ticker, side, bought_at FROM bet_results"):
                t = ts(b["bought_at"])
                if t: bought.setdefault((b["ticker"], b["side"]), t)
            def res(e):
                pk = picks.get((e["ticker"], e["side"])) or {}
                try: return pk["result"], round(_pnl(pk), 2) if pk["result"] in ("won", "lost") else None
                except Exception: return None, None
            full = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=1 ORDER BY ev_cents DESC", (rid,))
            for e in full:
                P("FULL1216", (e["label"] or "")[:70], e["side"], e["price"], "prob=%.3f" % e["prob"], res(e),
                  "held_before=%s" % ((e["ticker"], e["side"]) in bought and bought[(e["ticker"], e["side"])] < rt), "bought=%s" % bought.get((e["ticker"], e["side"])))
            lk = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=2 ORDER BY prob DESC, ev_cents DESC", (rid,))
            elig = [e for e in lk if not is_hidden(e, cfg) and not closing.practice_only(e, cfg)
                    and not ((e["ticker"], e["side"]) in bought and bought[(e["ticker"], e["side"])] < rt)]
            for i, e in enumerate(elig):
                P("LK1216", i + 1, "shown" if i < 8 else "hidden", (e["label"] or "")[:70], e["side"], e["price"], "prob=%.3f" % e["prob"], res(e),
                  "start=%s" % starts.get(e["ticker"]), "bought=%s" % bought.get((e["ticker"], e["side"])))
    except Exception:
        P("D ERR", traceback.format_exc()[-900:])
    # E. combos closed after midnight ET
    try:
        for r in db.q("SELECT key, ticker, label, status, pnl, day, at, bought_at FROM bet_results WHERE kind='combo' AND at >= '2026-12-31T05:00'"):
            P("COMBOAT", json.dumps(dict(r)))
    except Exception:
        P("E ERR", traceback.format_exc()[-400:])
    # F. Reflect text
    try:
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p); h = open(p).read()
        i = h.find("<section id='reflect'>"); j = h.find("</section>", i)
        t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", h[i:j])))
        P("REFLECT", re.sub(r"(\s*\|\s*)+", " | ", t)[:7000])
        P("STAMP", re.findall(r"data-stamp='([^']+)'", h)[:1])
    except Exception:
        P("F ERR", traceback.format_exc()[-600:])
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
