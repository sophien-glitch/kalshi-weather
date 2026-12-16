"""Temporary probe (Dec 16 night review): her bets for Dec 15 ET, encrypted with a one-time public key
before printing. Reads the database only."""
import base64, json, os, subprocess, tempfile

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


def run(db, cfg):
    out = {}
    rows = [dict(r) for r in db.q("""SELECT * FROM bet_results
        WHERE day >= '2026-12-15' OR ticker LIKE '%26DEC15%' OR ticker LIKE '%26DEC16%'""")]
    for r in rows:
        pk = db.q("""SELECT category, tier, prob, price, fee, created_at, result FROM picks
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
