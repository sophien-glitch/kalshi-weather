"""Temporary study (Dec 16, progress bar redesign): the page as it draws now plus practice pick
counts by kind, locked with a one-time key so only ciphertext leaves the run. Removed right after."""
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


def run_probe(db, cfg, out):
    from .digest import write_digest
    from . import learning as L
    tmp = os.environ.get("RUNNER_TEMP", tempfile.gettempdir())
    page = os.path.join(tmp, "page.html")
    data = {"now": datetime.now(timezone.utc).isoformat()}
    try:
        write_digest(db, cfg, page)
        data["page"] = base64.b64encode(gzip.compress(open(page, "rb").read())).decode()
    except Exception as e:  # noqa
        data["page_err"] = type(e).__name__ + " " + str(e)[:200]
    try:
        data["health"] = {k: {kk: v for kk, v in st.items() if kk != "kept_off"} for k, st in L.kind_health(db, cfg).items()}
        ps = L.practice_summary(db, cfg)
        data["groups"] = ps["groups"]
        rows = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL "
                    "AND category IN ('props','sports','weather','combo')")
        cut = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        first_k, first_w = {}, {}
        dump = []
        for r in rows:
            k = L.pick_group(r)
            w = L.practice_reason(r, cfg)
            md = str(r["market_date"] or "")[:10]
            if md:
                if k not in first_k or md < first_k[k]:
                    first_k[k] = md
                if w and (w not in first_w or md < first_w[w]):
                    first_w[w] = md
            if (r["created_at"] or "") >= cut:
                cost = (r["price"] or 0) + (r["fee"] or 0)
                dump.append([k, w, int(L.on_bet_now(r, cfg)), str(r["created_at"]), md,
                             int(r["result"] == "won"), round(cost, 4)])
        data["rows"] = dump
        data["first_k"], data["first_w"] = first_k, first_w
        op = db.q("SELECT * FROM picks WHERE (result IS NULL OR result NOT IN ('won','lost')) AND price IS NOT NULL "
                  "AND category IN ('props','sports','weather','combo') AND created_at >= ?", (cut,))
        data["open"] = [[L.pick_group(r), L.practice_reason(r, cfg), int(L.on_bet_now(r, cfg)), str(r["created_at"]),
                         str(r["market_date"] or "")[:10]] for r in op]
    except Exception as e:  # noqa
        import traceback
        data["study_err"] = traceback.format_exc()[-1500:]
    blob = json.dumps(data, default=str).encode()
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "pub.pem"), "w").write(PUB)
        key = os.urandom(32).hex().encode()
        open(os.path.join(d, "k"), "wb").write(key)
        ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", os.path.join(d, "pub.pem"),
                             "-in", os.path.join(d, "k"), "-pkeyopt", "rsa_padding_mode:oaep"],
                            capture_output=True, check=True).stdout
        ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-pass",
                             "file:" + os.path.join(d, "k"), "-a", "-A"], input=blob, capture_output=True,
                            check=True).stdout.decode()
    print("PROBEKEY " + base64.b64encode(ek).decode())
    for i in range(0, len(ct), 4000):
        print(f"PRB {i // 4000:05d} {ct[i:i + 4000]}")
    print("probe: done")
