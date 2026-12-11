"""Temporary probe: which open bets Game day drops and why. Her bets are private and the
run log is public, so the result is encrypted with a one-time public key before printing."""
import base64, json, os, subprocess, tempfile
from .kinds import series_of, is_combo_ticker
from . import gameday as gd

PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAwPubYOUJxaAVZeYRRFAp
/s9EMI+eS+n4x34fNGfSatP7T4omzm+5EGHWAEDgwpJ/OqdbPJsqHJB5HKyQg7qF
tP/pfhYx7CwCoVF6LL124EtpI+EgJreap65ahO+4MIB/qBRA61hJm9EsxOctvEbb
lKUDcxvpx8ZhANw5YArjotiULyht3Atnuq1tPylGzHIKk63PJZkD3/4UrNHvx8+Q
MCgfOGBJFzmHHwBOrC8BMme19bQbh8uHM0wP4dk5jDMsAi3xI+3zg3xZdL6LI8tp
gg2GNzSXF/bPvh0AbhpGSA2kv9XFdhp7x4h7qVzDtk9GqdhFe1qgIA6dbqRpKVVF
u5K48zv4nNYa8v1SIRiT+h8ptcrIG63uDIkEABrw5EYAGODeYITfwkXxolB4WATw
th/zUFyyRkDNNCrxPfFrqJ79+LZeHbQxosLjABT5ws+mQQ/PzJ4zDQr/Hnj/Tk6u
4mpm8mYg93s1Hl8H2a3Ci8Y7kVqI3KudgZdnjxnDdWb7AgMBAAE=
-----END PUBLIC KEY-----"""


def run(db):
    out = {}
    bets = gd._open_bets(db)
    data = gd.load(db) or {}
    out["built_at"] = data.get("built_at")
    shown = {(b["tk"], b["side"]) for b in data.get("bets") or []}
    um = {(b["tk"], b["side"]) for b in data.get("unmatched") or []}
    cb = {(c["tk"], c["side"]) for c in data.get("combos") or []}
    wx = {(w["tk"], w["side"]) for w in data.get("weather") or []}
    rows = []
    for (t, s), b in bets.items():
        info = None if is_combo_ticker(t) else gd.parse_bet(t, b["label"])
        where = ("shown" if (t, s) in shown else "unmatched" if (t, s) in um else "combo" if (t, s) in cb
                 else "weather" if (t, s) in wx else "missing")
        rows.append({"tk": t, "side": s, "series": series_of(t), "label": b["label"], "n": b["n"], "wait": b["wait"],
                     "parsed": bool(info), "date": str(info["date"]) if info else None, "where": where})
    out["rows"] = rows
    try:
        out["bet_cols"] = [dict(r) for r in db.q("SELECT status, count(*) n, max(at) last FROM bet_results GROUP BY status")]
    except Exception as e:
        out["bet_cols"] = str(e)
    try:
        out["games"] = [{"key": g["key"], "date": g["date"], "start": g["start"]} for g in data.get("games") or []]
    except Exception as e:
        out["games"] = str(e)
    blob = json.dumps(out, default=str).encode()
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "pub.pem"), "w").write(PUB)
        key = os.urandom(32).hex().encode()
        open(os.path.join(d, "k"), "wb").write(key)
        ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", os.path.join(d, "pub.pem"),
                             "-in", os.path.join(d, "k"), "-pkeyopt", "rsa_padding_mode:oaep"], capture_output=True, check=True).stdout
        ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-pass",
                             "file:" + os.path.join(d, "k"), "-a", "-A"], input=blob, capture_output=True, check=True).stdout
    print("PROBEKEY " + base64.b64encode(ek).decode())
    print("PROBEDATA " + ct.decode())
