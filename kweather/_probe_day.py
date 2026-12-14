"""Temporary probe (Dec 13 review): her bets for Dec 13 ET, encrypted with a one-time public key
before printing. Reads the database only."""
import base64, json, os, subprocess, tempfile

PUB = """-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAuLw2wHYpMl4q1Clib2+Q
iNkXyYDN7v0BTpkvU8OV6ylY/XMGr/6uLH7gkElJOtNdkvzibl68l1OB8b30HXCJ
MxNFSeXTnJPeISZ1TJgef35e4LVmubcb/EXLKYZbCh7RekjjTgT22PMvgfq5dp6u
fHNpyzCUmnYnGOVtyeO/2wNgW9puPLjHgzFF1OoNvsGD1OaTvkdPX1WkGVLTeEE1
IrLd8clgXA7Vvd6PQ5hAKrO5UrzXOKCj7RSdYhiOxXGLqtY4z8WZWI7PjY4EG788
nB1+fU5eza/IrlTB+bZo+oIYoznxIJJFF2kPY7k0ZWbXpZFbiHURKS34I5lEhkT8
rJBLj1EHTdIq7yN9lPLFOknSGOXCmO6j+uOz/hOlym3Zx9q+iJFHvxNy3Nn4qG9e
FdEhzsB9gQEuP8KPNvjODveEXzYppnfsLEbj+5+MZ6XEtkfup5WM4UQN2fr4R2PD
ZvoeJm3UfWg+QXgwvu+LZxTVusjShnVv1saToK5BHUQZAgMBAAE=
-----END PUBLIC KEY-----"""


def run(db, cfg):
    out = {}
    rows = [dict(r) for r in db.q("""SELECT * FROM bet_results
        WHERE day >= '2026-12-13' OR ticker LIKE '%26DEC13%' OR ticker LIKE '%26DEC14%'""")]
    for r in rows:
        pk = db.q("""SELECT category, tier, prob, price, fee, created_at, result, label FROM picks
                     WHERE ticker=? AND side=?""", (r["ticker"], r["side"]))
        r["pick"] = dict(pk[0]) if pk else None
        r["pick_other_side"] = bool(db.q("SELECT 1 FROM picks WHERE ticker=? AND side!=?", (r["ticker"], r["side"])))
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
    for r in db.q("""SELECT category, ticker, side, tier, price, fee, result, created_at FROM picks
                     WHERE market_date IN ('2026-12-13','2026-12-14') AND result IN ('won','lost')"""):
        s = str(r["ticker"]).split("-")[0] + "|" + r["side"] + "|" + (r["tier"] or "-")
        d = pr.setdefault(s, [0, 0, 0.0])
        cost = (r["price"] or 0) + (r["fee"] or 0)
        d[0] += 1; d[1] += r["result"] == "won"; d[2] += (1 - cost) if r["result"] == "won" else -cost
    out["practice_dec13"] = pr
    kinds = {}
    for r in db.q("""SELECT ticker, side, price, fee, result, created_at FROM picks
                     WHERE category='props' AND result IN ('won','lost') AND created_at >= '2026-12-05'"""):
        s2 = str(r["ticker"]).split("-")[0] + "|" + r["side"] + "|" + ("75+" if (r["price"] or 0) >= 0.75 else "<75") + "|" + str(r["created_at"])[:10]
        d = kinds.setdefault(s2, [0, 0, 0.0])
        cost = (r["price"] or 0) + (r["fee"] or 0)
        d[0] += 1; d[1] += r["result"] == "won"; d[2] += (1 - cost) if r["result"] == "won" else -cost
    out["kinds"] = kinds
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
