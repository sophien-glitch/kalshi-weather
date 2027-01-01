"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsbxFIJ00cXV6yZ+xymz3
lgaocT5cMOKi8QIyr3n+XBdPpT1IV5Eotn3sWiA1ybljDj0M0/dagjKEXnHcB3BB
m1x9zMdHfWkQS1qn1gtRub/ngVUYmTGA91TJA2bbJqZS8ugeUMK0OKml9s5raSB7
e2zej5iXEdnm9rv9HL/bSDfc5M3DlzUk3v3HVgKQ2bfAwryGeM1ufquFWZb65uND
ADzVGNo9UHpnMtF/4GIroZ/naUYd0akFR483m+RsgTXA8dnV2a+091jcmnmX9XQG
fON0M0kbGegtH9fmzHrkil+Xt8+J0jO4Z0DOofU6w2O2AFSNCX7dmLa7GpN8xdmT
zTZNol38JOn7jgHvEfoW9droSakTg0spwNM39wbH8RmsyELN2yPSvv17Ycxqp4I+
/m3ewvTqoKHukO1CtiERnHHsGL4k2ZqVmFAHPzSB2xBcbZ+mjALa5mNHVT86aRUV
M8At8TKyVafWVmWkDU6knLpMscys63qC6uiBaQQmGFczAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback, re
    from collections import defaultdict, Counter
    from datetime import datetime, timezone
    from .digest import _game_day
    from .http import Http
    from .config import user_agent
    from .sources.kalshi import KalshiClient, parse_market
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    http = Http(user_agent(cfg))
    B = "https://site.api.espn.com/apis/site/v2/sports"
    def ts(s):
        if not s: return None
        try: t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception: return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    # 1. start times for Dec 31 bets with no saved start
    try:
        starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
        boards = {}
        for sp, extra in (("basketball/mens-college-basketball", {"groups": "50", "limit": "500"}),
                          ("basketball/womens-college-basketball", {"groups": "50", "limit": "500"}),
                          ("hockey/nhl", {}), ("football/college-football", {}), ("basketball/nba", {})):
            evs = []
            for d in ("20261231", "20270101"):
                try:
                    j = http.get_json(f"{B}/{sp}/scoreboard", params=dict(extra, dates=d)) or {}
                    evs += j.get("events") or []
                except Exception as e:
                    P("BOARDERR", sp, d, str(e)[:100])
            boards[sp] = evs
            P("BOARD", sp, len(evs))
        SP = {"KXNCAAMBGAME": "basketball/mens-college-basketball", "KXNCAAWBGAME": "basketball/womens-college-basketball",
              "KXNHLGAME": "hockey/nhl", "KXNCAAFGAME": "football/college-football", "KXNBAGAME": "basketball/nba"}
        def norm(s): return re.sub(r"[^a-z0-9]", "", str(s or "").lower().replace("state", "st").replace("saint", "st"))
        def find(tk, label):
            series, ev, side = (tk.split("-") + ["", ""])[:3]
            code = ev[7:]
            cands = []
            for e in boards.get(SP.get(series), []):
                comp = (e.get("competitions") or [{}])[0]
                cs = comp.get("competitors") or []
                ab = [str((c.get("team") or {}).get("abbreviation") or "").upper() for c in cs]
                names = [[norm((c.get("team") or {}).get(k)) for k in ("location", "shortDisplayName", "displayName", "name")] for c in cs]
                score = 0
                if len(ab) == 2 and code in (ab[0] + ab[1], ab[1] + ab[0]): score = 3
                elif side.upper() in ab: score = 2
                if any(norm(label) == n for nn in names for n in nn): score = max(score, 2)
                elif any(norm(label) and n.startswith(norm(label)) for nn in names for n in nn): score = max(score, 1)
                if score: cands.append((score, e.get("date"), e.get("name"), e.get("id")))
            cands.sort(key=lambda x: -x[0])
            if cands and (len(cands) == 1 or cands[0][0] > cands[1][0]):
                return cands[0]
            return ("AMBIG" if cands else "NONE", len(cands), [c[2] for c in cands[:3]])
        g = defaultdict(lambda: [0, 0, 0.0, 0.0])
        for r in db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')"):
            if _game_day(r) != "2026-12-31" or r["followed_pick"]: continue
            tk = r["ticker"]; s0 = starts.get(tk); how = "saved"
            if not s0:
                f = find(tk, r["label"])
                if isinstance(f[0], int):
                    s0, how = ts(f[1]), "espn:" + str(f[2])[:40]
                else:
                    how = "nomatch:" + json.dumps(f)[:160]
            bt = ts(r["bought_at"])
            w = "?" if not s0 or not bt else ("before" if bt < s0 else "during")
            paid = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            series = tk.split("-")[0]
            for k in (w, w + "|" + series):
                x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0; x[3] += paid
            P("OWN", w, (r["label"] or "")[:30], series, "pnl=%+.2f" % (r["pnl"] or 0), "bought=%s start=%s" % (str(bt)[:16], str(s0)[:16]), how)
        for k, x in sorted(g.items()): P("OWNWHEN", k, "n=%d ahead=%d pnl=%+.2f paid=%.2f" % tuple(x))
    except Exception:
        P("ERR1", traceback.format_exc()[-900:])
    # 3. box scores
    try:
        for e in boards.get("basketball/nba", []):
            comp = (e.get("competitions") or [{}])[0]
            abs_ = [(c.get("team") or {}).get("abbreviation") for c in comp.get("competitors") or []]
            if not set(abs_) & {"SA", "OKC", "NY", "NYK"}: continue
            sc = [((c.get("team") or {}).get("abbreviation"), c.get("score")) for c in comp.get("competitors") or []]
            P("GAME", e.get("name"), str(e.get("date"))[:16], sc)
            sm = http.get_json(f"{B}/basketball/nba/summary", params={"event": e.get("id")}) or {}
            for tm in (sm.get("boxscore") or {}).get("players") or []:
                for st in tm.get("statistics") or []:
                    labels = st.get("labels") or st.get("keys") or []
                    for a in st.get("athletes") or []:
                        nm = (a.get("athlete") or {}).get("displayName") or ""
                        if any(x in nm for x in ("Dylan Harper", "Hartenstein", "Josh Hart")):
                            P("BOX", nm, "starter=%s" % a.get("starter"), "dnp=%s" % a.get("didNotPlay"), dict(zip(labels, a.get("stats") or [])))
            for pl in (sm.get("plays") or [])[-1:]:
                P("LASTPLAY", (pl.get("text") or "")[:80])
    except Exception:
        P("ERR3", traceback.format_exc()[-900:])
    # 2. injury-protected twins
    try:
        k = KalshiClient(http, cfg["kalshi"]["base_urls"])
        for s in ("KXNBAPTS", "KXNBAREB", "KXNBAAST", "KXNBA3PT"):
            std = {m["ticker"]: parse_market(m) for m in k.open_markets(s)}
            prot = {m["ticker"]: parse_market(m) for m in k.open_markets(s + "PROT")}
            base = lambda t: t.replace(s + "PROT-", s + "-", 1)
            both = [t for t in prot if base(t) in std]
            gaps = [round(((prot[t]["yes_ask"] or 0) - (std[base(t)]["yes_ask"] or 0)) * 100) for t in both if prot[t]["yes_ask"] and std[base(t)]["yes_ask"]]
            evs_std = {t.split("-")[1] for t in std}; evs_prot = {t.split("-")[1] for t in prot}
            P("TWINS", s, "std=%d prot=%d both=%d std_events=%d prot_events=%d" % (len(std), len(prot), len(both), len(evs_std), len(evs_prot)),
              "gap_c=%s" % sorted(Counter(gaps).items()), "prot_only=%d" % len([t for t in prot if base(t) not in std]))
            vol = [(prot[t]["volume"] or 0, std[base(t)]["volume"] or 0) for t in both]
            P("TWINVOL", s, "prot_vol=%d std_vol=%d" % (sum(a for a, b in vol), sum(b for a, b in vol)))
            sample = [(t, std[base(t)]["yes_ask"], prot[t]["yes_ask"]) for t in both[:4]]
            P("TWINSAMPLE", s, sample)
    except Exception:
        P("ERR2", traceback.format_exc()[-900:])
    try:
        rows = db.q("SELECT ticker, followed_pick, day FROM bet_results WHERE ticker LIKE 'KXNBA%' OR ticker LIKE 'KXNFL%'")
        c = Counter()
        for r in rows:
            s = r["ticker"].split("-")[0]
            if s.endswith("GAME"): continue
            c[("prot" if "PROT" in s else "std", str(r["day"])[:7])] += 1
        P("HERPROT", sorted(c.items()))
        pm = db.q("SELECT COUNT(*) n, SUM(twin_ticker IS NOT NULL) t, AVG(CASE WHEN twin_yes_ask IS NOT NULL AND yes_ask IS NOT NULL THEN (twin_yes_ask - yes_ask)*100 END) gap FROM pick_marks WHERE ticker LIKE 'KXNBA%'")
        P("PICKMARKS", dict(pm[0]))
    except Exception:
        P("ERR2b", traceback.format_exc()[-600:])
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
