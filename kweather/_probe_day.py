"""Temporary probe (Dec 15 daily review): Dec 14 bets and practice, encrypted with a one-time
public key before printing, because the run log is public. Reads the database only."""
import base64, json, os, subprocess, tempfile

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


def run(db, cfg):
    out = {}
    rows = [dict(r) for r in db.q("""SELECT * FROM bet_results
        WHERE day >= '2026-12-14' OR ticker LIKE '%26DEC14%' OR ticker LIKE '%26DEC15%'""")]
    for r in rows:
        pk = db.q("""SELECT category, tier, prob, price, fee, created_at, result, label FROM picks
                     WHERE ticker=? AND side=?""", (r["ticker"], r["side"]))
        r["pick"] = dict(pk[0]) if pk else None
        r.pop("line", None); r.pop("source", None)
    out["rows"] = rows
    tot = {}
    for r in db.q("""SELECT followed_pick f, status, COUNT(*) n, SUM(pnl) pnl, SUM(fees) fees,
                     SUM(price*contracts) paid, MIN(day) first FROM bet_results
                     WHERE status IN ('won','lost','sold') GROUP BY 1,2"""):
        tot[f"{'app' if r['f'] else 'own'}|{r['status']}"] = {k: r[k] for k in ("n", "pnl", "fees", "paid", "first")}
    out["alltime"] = tot
    since = {}
    for r in db.q("""SELECT followed_pick f, COUNT(*) n, SUM(pnl) pnl, SUM(price*contracts) paid FROM bet_results
                     WHERE status IN ('won','lost','sold') AND day >= '2026-11-20' GROUP BY 1"""):
        since["app" if r["f"] else "own"] = dict(r)
    out["since_nov20"] = since
    pr = {}
    for r in db.q("""SELECT category, ticker, side, tier, price, fee, result FROM picks
                     WHERE market_date = '2026-12-14' AND result IN ('won','lost')"""):
        s = str(r["ticker"]).split("-")[0] + "|" + r["side"] + "|" + (r["tier"] or "-")
        d = pr.setdefault(s, [0, 0, 0.0])
        cost = (r["price"] or 0) + (r["fee"] or 0)
        d[0] += 1; d[1] += r["result"] == "won"; d[2] += (1 - cost) if r["result"] == "won" else -cost
    out["practice_dec14"] = pr
    out["open_dec14"] = db.q("""SELECT COUNT(*) n FROM picks WHERE market_date='2026-12-14'
                               AND (result IS NULL OR result NOT IN ('won','lost'))""")[0]["n"]
    out["meta"] = [dict(r) for r in db.q("SELECT * FROM bet_meta")]
    blob = json.dumps(out, default=str).encode()
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "pub.pem"), "w").write(PUB)
        key = os.urandom(32).hex().encode()
        open(os.path.join(d, "k"), "wb").write(key)
        ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", os.path.join(d, "pub.pem"),
                             "-in", os.path.join(d, "k"), "-pkeyopt", "rsa_padding_mode:oaep"],
                            capture_output=True, check=True).stdout
        ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-pass",
                             "file:" + os.path.join(d, "k"), "-a", "-A"], input=blob, capture_output=True,
                            check=True).stdout
    print("PROBEKEY " + base64.b64encode(ek).decode())
    print("PROBEDATA " + ct.decode())
