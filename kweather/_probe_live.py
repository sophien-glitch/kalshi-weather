"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA5602cBXfZPk52aFqaYN+
95E+nJExSrOiEEw9vvBwsWvHKEzFPMZlD6Wu9Sug0x1qY35Cl50Ncg86fwtqyWEf
PtNcjY4/mrZL0+ex8Sx+vzEcgRl0dZgn2Eker14ZmjXs7Issd6C7TFEUtXJtwepe
dk6+8DM7bvvVVfqOWuwm8MdvDwzVPyjMYR+pzsOwveCe6Dba3ZOYC8sB4E7Ai9Oz
IJnTAu0GKKijmQ11dle2vezOZlzqcUcPekbUOpq4ZAqPMLNDe/06B3uYhR5g9j7S
bzc+J8f9mDh20+zx8BjokgNq+d1/NQ1PvdRyAPz7XYVFg8tLI3Cn6XesjuK86Jfq
2tOtLq61iJyT6F5yhcjAuP3wpGYLCpUKYODtmcj5CV3M9lTmjmli0a+7TI97In0+
RTP8MKofnVPf3DN8gFoVzNLdlTPOZlOmUDJfAVgUH0ahhJu107ZLIgvY+csbUyiG
2PDXCWOtFEnrYZ1YnjykJW85cqEW8PPmnXJZGy0mY9PDAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json
    from datetime import datetime, timezone, timedelta
    out = ["START"]
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        frac = db.q("SELECT key, label, ticker, side, price, contracts, fees, pnl, status, day, kind, legs, at, bought_at, followed_pick FROM bet_results WHERE ABS(contracts - ROUND(contracts)) > 0.001")
        P("FRAC n=%d pnl=%.2f" % (len(frac), sum(r["pnl"] or 0 for r in frac)), json.dumps([dict(r) for r in frac][:30]))
        small = db.q("SELECT COUNT(*) n, SUM(pnl) p FROM bet_results WHERE contracts < 1")[0]
        P("UNDER1", dict(small))
        from .digest import _game_day
        rows = db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')")
        for r in rows:
            d = _game_day(r)
            if d == "2026-12-29" or (r["label"] or "").startswith("Yaxel"):
                P("ROW", d, json.dumps({k: r[k] for k in r.keys() if k not in ("note",)}))
    except Exception:
        P("A ERR", traceback.format_exc()[-700:])
    try:
        from .http import Http
        from .sources.kalshi_account import KalshiAccount
        acct = KalshiAccount(Http("kalshi-weather-app"), cfg["kalshi"]["base_urls"])
        since = (datetime.now(timezone.utc) - timedelta(days=3)).timestamp()
        want = lambda t: ("LENDEBORG" in t.upper()) or t.upper().startswith("KXMVE")
        for f in acct.fills(since):
            t = f.get("ticker") or f.get("market_ticker") or ""
            if want(t):
                P("FILL", json.dumps({k: v for k, v in f.items() if k not in ("order_id", "trade_id", "fill_id", "client_order_id")}))
        for s in acct.settlements(since):
            t = s.get("ticker") or ""
            if want(t):
                P("SETTLE", json.dumps(s))
    except Exception:
        P("B ERR", traceback.format_exc()[-700:])
    try:
        for t in ("cut_practice", "safer_practice", "pinnacle_practice", "ingame_fav", "started_keep", "ingame_half",
                  "college_form_practice", "hourly_live", "longshot_trials", "combo_test", "game_line_picks", "exec_test",
                  "wx_practice", "new_source_checks", "polymarket_checks", "ingame_moments", "waiting_orders_practice"):
            cols = [r["name"] for r in db.q(f"PRAGMA table_info({t})")]
            if not cols:
                continue
            dc = next((c for c in ("market_date", "day", "date", "game_date", "enrolled_at", "created_at", "logged_at", "first_at") if c in cols), None)
            rc = "result" if "result" in cols else None
            w = f"WHERE {rc} IS NOT NULL" if rc else ""
            r = db.q(f"SELECT MIN({dc}) a, MAX({dc}) b, COUNT(*) n FROM {t} {w}")[0] if dc else None
            P("SPAN", t, dc, rc, dict(r) if r else None)
        P("TABLES", [r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")])
    except Exception:
        P("C ERR", traceback.format_exc()[-700:])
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
