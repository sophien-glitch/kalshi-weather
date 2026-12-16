"""Temporary study (Dec 16): practice picks by kind and game day for the weekly-sport options,
which tests cover each kind, and the paused smaller-bet types. App picks only, locked with a
one-time key so only ciphertext leaves the run. Removed right after."""
import base64, gzip, json, os, subprocess, tempfile
from datetime import datetime, timezone, timedelta

PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA9glwWo/Hrjpd2mbHyrVz
0EA8xJJ0qNvmuI+J8vDouvBaiOdHMx8igt99ImmETZRxeInPs5Rb8F8agRxxstr+
gnvcWT4Pv6qbRfat1hZmpjSK+pVGHGdW780XeMS0OUeEz7yCBIoPHPRgLGU08DWl
7p4EWEUf3tzEYOpnQimckk4KelZVzxUkYO+srpEeHdtfbWGW1yypk73a+dpau/vz
L9O6zBJ08kl7e0W8QInJIYmK/RDCOcp67L+7ezQ+M/HKFBPYYU3fHYYwHVqB4g+O
5BX+n/UjaMsS5fVw88Q0f8R5wCsoRgn/lsBNNm/fFB86zEQPV82xgs+EHRA8dcGB
W+BX7f38J1davt3AwiVLwovNE5Ft0KQP5XFVqhyQ6t/hNfWRIY2/Gx4Jvi/OWZM9
+BuFDzCM1WC0+Mb/vnRLrzJ07BbDwcRMSQCctHw4BdHtgvbGhAz694s2p7qekEpV
QcRr7+ovU2SJUNvtTQ3dTNffoweVW56bNHXgsLg/bfSrAgMBAAE=
-----END PUBLIC KEY-----"""


def _tab(db, sql, args=()):
    try:
        return [list(r) for r in db.q(sql, args)]
    except Exception as e:  # noqa
        return [["err", type(e).__name__, str(e)[:120]]]


def run_probe(db, cfg, out):
    from . import learning as L
    data = {"now": datetime.now(timezone.utc).isoformat()}
    try:
        cut = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
        rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL "
                    "AND category IN ('props','sports','weather','combo') AND created_at >= ?", (cut,))
        data["rows"] = [[L.pick_group(r), L.practice_reason(r, cfg), int(L.on_bet_now(r, cfg)), str(r["created_at"]),
                         str(r["market_date"] or "")[:10], int(r["result"] == "won"),
                         round((r["price"] or 0) + (r["fee"] or 0), 4), str(r["ticker"] or "").split("-")[0],
                         r["side"], r["tier"] if "tier" in r.keys() else None, str(r["ticker"]), str(r["event_ticker"] or "")]
                        for r in rows]
        op = db.q("SELECT * FROM picks WHERE (result IS NULL OR result NOT IN ('won','lost')) AND price IS NOT NULL "
                  "AND created_at >= ?", ((datetime.now(timezone.utc) - timedelta(days=10)).isoformat(),))
        data["open"] = [[L.pick_group(r), L.practice_reason(r, cfg), str(r["market_date"] or "")[:10], str(r["ticker"])] for r in op]
        from .closing import paused_types
        data["paused"] = [[list(k), {kk: (vv if isinstance(vv, (int, float, str)) else str(vv)) for kk, vv in (v or {}).items()}]
                          for k, v in paused_types(db, cfg).items()]
        data["src"] = _tab(db, "SELECT source, ticker, side, verdict FROM src_check")
        data["poly"] = _tab(db, "SELECT ticker, side, verdict FROM poly_check")
        data["waitp"] = _tab(db, "SELECT ticker, side FROM waiting_practice")
        data["safer"] = _tab(db, "SELECT pick_ticker FROM safer_practice")
        data["pin"] = _tab(db, "SELECT * FROM pinnacle_practice LIMIT 3")
        data["pincount"] = _tab(db, "SELECT count(*) FROM pinnacle_practice")
        data["learn"] = _tab(db, "SELECT name FROM sqlite_master WHERE type='table'")
    except Exception:  # noqa
        import traceback
        data["err"] = traceback.format_exc()[-1500:]
    tmp = os.environ.get("RUNNER_TEMP", tempfile.gettempdir())
    raw = gzip.compress(json.dumps(data, default=str).encode())
    key = os.urandom(32).hex()
    pf = os.path.join(tmp, "pub.pem"); open(pf, "w").write(PUB)
    rf = os.path.join(tmp, "raw.bin"); open(rf, "wb").write(raw)
    enc = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-a", "-A", "-in", rf,
                          "-pass", "pass:" + key], capture_output=True, text=True).stdout
    kf = os.path.join(tmp, "k.txt"); open(kf, "w").write(key)
    ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pf, "-pkeyopt", "rsa_padding_mode:oaep",
                         "-in", kf], capture_output=True).stdout
    out("PROBEKEY " + base64.b64encode(ek).decode())
    for i in range(0, len(enc), 4000):
        out(f"PRB{i // 4000:04d} " + enc[i:i + 4000])
    os.remove(kf); os.remove(rf)
