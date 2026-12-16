"""TEMPORARY (Dec 16): Game day as the live page draws it. Runs the page's own Cloudflare
functions (scores, prices) in Node. Read-only public GETs; output encrypted."""
import base64, json, os, subprocess, tempfile

PUB = open(os.path.join(os.path.dirname(__file__), "_probe_pub.pem")).read()

JS = r"""
import fs from 'fs';
const [, , fn, q] = process.argv;
const mod = await import(fn);
const r = await mod.onRequestGet({ request: new Request('https://x/api?' + q) });
process.stdout.write(await r.text());
"""


def run_probe(db, cfg, out):
    from . import gameday
    res = {"errors": []}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        d = gameday.load(db) or {}
        res["data"] = d
    except Exception as e:
        res["errors"].append("load " + str(e)[:120]); d = {}
    games = sorted(d.get("games") or [], key=lambda g: g.get("start") or "")[:36]
    g = ",".join(f"{x['sport']}|{x['id']}|{x.get('date') or ''}" for x in games)
    tks = sorted({b["tk"] for b in d.get("bets") or [] if b.get("tk")})[:200]
    with tempfile.TemporaryDirectory() as t:
        open(os.path.join(t, "r.mjs"), "w").write(JS)
        for name, fn, q in (("live", "gameday.js", "g=" + g), ("prices", "prices.js", "t=" + ",".join(tks))):
            try:
                p = subprocess.run(["node", os.path.join(t, "r.mjs"), "file://" + os.path.join(root, "functions", "api", fn), q],
                                   capture_output=True, text=True, timeout=120)
                res[name] = json.loads(p.stdout) if p.stdout else {"err": p.stderr[-300:]}
            except Exception as e:
                res["errors"].append(name + " " + str(e)[:120])
    from datetime import datetime, timezone
    res["now"] = datetime.now(timezone.utc).isoformat()
    blob = json.dumps(res, default=str).encode()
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
