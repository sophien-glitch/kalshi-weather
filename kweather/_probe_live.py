"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxWsN1Zt10zXH71VPNqlY
3TxHbYK+QTFnibcer0c3Q3AC2ddtT6t/TOLFKN0hxqMFpxPvX23LzKlaFoIHS3YB
euLbrMJhmAy7kAfsRMjQSIh7pmoH5GQlGL3LFL1bGqHN3A4FElHlU+2hv4yxQ5Od
8dlOf/UL5yKOvWxEyJpd6OEgnDAHmLJ4WrHT3cyj6jIz1tcNnr8iE9uzQAg6fUPg
YMOrrQaVVS68IIaCIM3dcP2/K3Rn/jAlvtvNHdXzSeoThEQd6R0xM6V39Z8yKDd7
LZvi6g+tPrAP3M6zMkY4J2pGHYnAMBqtuuYUi2C1y1zsZsE9yqi3Mk1vKVzRZFnv
8c53lQB8x+jzADz5OtzdTJlfTBwAbshcaMZ19gtpAqmBcGgM7ub9eF1dAuzVIpIM
vMpTJIKMef2ikPZyUc6wxTYp+4f1pCcfe5ziBDntwyn/cDGdVhtW6KnW15HZNVY0
eeo39liZDDIz6dUZzjjiSuck+dziHevxY1HGc8lveMExAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, traceback, re
    from collections import defaultdict
    from datetime import datetime, timezone
    from .digest import _game_day
    from . import closing
    out = ['START']
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try: closing.use_db(db)
    except Exception: pass
    def ts(s):
        if not s: return None
        try: t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception: return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
    def start_of(tk):
        s = starts.get(tk)
        if s: return s, "ms"
        sib = tk.replace("PROT", "", 1)
        if starts.get(sib): return starts[sib], "sib"
        try:
            g = closing.game_start(tk)
            if g: return g, "gs"
        except Exception: pass
        # same event, any ticker
        ev = "-".join(tk.split("-")[:2])
        for k, v in starts.items():
            if v and (k.startswith(ev) or k.replace("PROT", "", 1).startswith(ev.replace("PROT", "", 1))):
                return v, "ev"
        return None, "none"
    try:
        g = defaultdict(lambda: [0, 0, 0.0, 0.0]); miss = []
        for r in db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')"):
            if _game_day(r) != "2026-12-31": continue
            s, how = start_of(r["ticker"]); bt = ts(r["bought_at"])
            w = "?" if not s or not bt else ("before" if bt < s else "during")
            who = "app" if r["followed_pick"] else "own"
            paid = (r["price"] or 0) * (r["contracts"] or 0) + (r["fees"] or 0)
            for k in (w, w + "|" + who):
                x = g[k]; x[0] += 1; x[1] += (r["pnl"] or 0) > 0; x[2] += r["pnl"] or 0; x[3] += paid
            if w == "?": miss.append((r["label"], r["ticker"]))
            P("W", w, how, who, (r["label"] or "")[:40], "pnl=%+.2f" % (r["pnl"] or 0), "bt=%s s=%s" % (str(bt)[11:16], str(s)[5:16]))
        for k, x in sorted(g.items()): P("WHEN", k, "n=%d ahead=%d pnl=%+.2f paid=%.2f" % tuple(x))
        P("MISS", miss[:40])
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
    try:
        for nm in ("harper", "hartenstein", "hart"):
            rows = db.q("SELECT game_date, player, minutes, played, stats, team_name FROM player_games WHERE league='NBA' AND lower(player) LIKE ? ORDER BY game_date", ("%" + nm + "%",))
            names = sorted({r["player"] for r in rows})
            for pl in names:
                if nm == "hart" and pl.lower() not in ("josh hart",): continue
                if nm == "harper" and "dylan" not in pl.lower(): continue
                rs = [r for r in rows if r["player"] == pl]
                cur = [r for r in rs if str(r["game_date"])[:10] == "2026-12-31"]
                pri = [r for r in rs if str(r["game_date"])[:10] < "2026-12-31" and r["played"]][-10:]
                avgm = sum(r["minutes"] or 0 for r in pri) / max(1, len(pri))
                P("PLAYER", pl, "today=%s" % ([(r["minutes"], (r["stats"] or "")[:300]) for r in cur]), "avg10min=%.1f" % avgm,
                  "last10=%s" % [(str(r["game_date"])[5:10], r["minutes"], re.findall(r'"(?:pts|points|reb|rebounds|PTS|REB)"\s*:\s*[\d.]+', r["stats"] or "")) for r in pri])
                team = (cur or rs or [{}])[-1]["team_name"] if rs else None
                inj = db.q("SELECT fetched_at, player, status, note FROM injury_reports WHERE league='NBA' AND team_name=? AND fetched_at >= '2026-12-31T12:00' AND fetched_at < '2027-01-01T03:00' AND status NOT IN ('Available','available') GROUP BY player, status ORDER BY fetched_at", (team,)) if team else []
                P("INJ", pl, team, [(str(i["fetched_at"])[11:16], i["player"], i["status"]) for i in inj][:14])
    except Exception:
        P("ERR2", traceback.format_exc()[-900:])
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
