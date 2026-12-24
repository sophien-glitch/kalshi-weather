"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAyb9o2DrwpQA/uOmSkSCl
QpIau93vaEDXwN7GENIGGE4MtbRwep4RErnlDmdYqtwGIo7l4R9sPWBUOPrpVYwp
EebCHEhDcU6+JWw9GZPOBEZlXdycU8PuJ//AwmQHlgxH2oKWXMaQw7KMQ//c1GaX
PSkVDo3SuQjok/nL+E2jn7YuzNQvRP6/ZL2LEXw5FCjhwEeHJn4Iw28SsvClNtdP
ofo0PLNlfbN3YLXKjqTyzz33s6XEYaYt/OzRgUX7MiDbCVQ9+3l/ekDTm1wvhGlz
wi9/tIyF/MuWBAQiKhTRjbxDszMVi+Xl9O9fQynaF5WArw4KFzTx1QStIJrigidC
2O7lObdM+pZBPG3K4ZsZFy4XDa9/eg5cXhX4cuQrlAOEgQec5PTI+dKF89FsH+Us
oukUgjm9A5fqZncnzb0G9d+offag1wwTZSbkFJ0yrROLX5jSEihzTPL/e3GXeKzJ
6X38rRu2I4Mvwwy7l2pNqGehR32QWsPAOg3ieY/jBvDxAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, os, traceback, urllib.request, urllib.error
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        for r in db.q("SELECT * FROM sports_meta"):
            P("META", json.dumps(dict(r)))
        for r in db.q("SELECT league, MAX(fetched_at) m, COUNT(*) n FROM sports_odds GROUP BY league"):
            P("ODDS", json.dumps(dict(r)))
        for r in db.q("SELECT source, key, MAX(fetched_at) m, COUNT(*) n FROM raw_responses WHERE fetched_at > '2026-12-01' AND source LIKE 'odds_api%' GROUP BY source, key"):
            P("RAW", json.dumps(dict(r)))
    except Exception:
        P("DB ERR", traceback.format_exc()[-800:])
    try:
        for r in db.q("SELECT fetched_at, source, key FROM raw_responses WHERE fetched_at > '2026-12-01' AND source LIKE 'odds_api%' ORDER BY fetched_at"):
            P("CALL", r["fetched_at"], r["source"], r["key"])
    except Exception:
        P("CALL ERR", traceback.format_exc()[-400:])
    key = (os.environ.get("ODDS_API_KEY") or "").strip()
    P("KEYSET", bool(key), len(key))
    for path in ("/v4/sports/", "/v4/sports/basketball_nba/odds/?regions=us&markets=h2h&oddsFormat=decimal"):
        req = urllib.request.Request("https://api.the-odds-api.com" + path, headers={"x-api-key": key, "user-agent": "kalshi-weather (read-only)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                h = {k.lower(): v for k, v in resp.headers.items() if k.lower().startswith("x-requests")}
                body = resp.read()
                P("API", path, resp.status, json.dumps(h), len(body))
        except urllib.error.HTTPError as e:
            h = {k.lower(): v for k, v in e.headers.items() if k.lower().startswith("x-requests")}
            P("API", path, e.code, json.dumps(h), e.read()[:400].decode("utf-8", "replace"))
        except Exception as e:
            P("API", path, "ERR", repr(e)[:300])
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
