"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAqbd0aycoZr+A6BRX6M4i
UfHf+n3/f8CiH97eQYOz+iI2SG9MmZ5roSRDT9J9wFG279FoGEveY6eZwduWIFGc
9ylBXG17xJPdqNyL5pp+DKS4TTJeE5cVee+Fx23Qm8PJEfwxItW0ALsFqfhEAEA6
KKvLRQCiTRKGElXM2+ACCwigh7wvPkwdUQft7mF2id/SKyw0G0ySqKJWMas9G4Jj
WEFVXVqjjO8OC4M0jXLD3YruWB+eW5vylXwpaSGvSawPky34gOKu3nMsbXWNLAg+
KoBlhNv92qW3Z5FqzPnFGFq/PextzOEoMIbvx1Y3Ed9RbRHO4gGeSsWxdSht/mud
FzJU+n76dZtNxnbM/aAKlcPXyfk+o51zD31NZz/VoUXgvGL1wFsRK1Wpdvr/Cs+J
d9OqSLrdp2YHVqrpEgHSks8bSsY7Q3jTIY4hZ6Z68VhoVKN9tuYldD/+w8U4F+yr
oqUsgzLbv0+/G9ovgS4pWV6fl80Z33Wwsd1aVYuE1uYNAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile
    from datetime import datetime, timezone, timedelta
    out = []
    try:
        def et(s):
            try:
                t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
                t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
                return (t - timedelta(hours=5)).date().isoformat()
            except Exception:
                return None
        for tbl, col in (("waiting_practice", "start"), ("hourly_practice", "close_time"),
                         ("ingame_fav", "logged_at"), ("ingame_half", "logged_at"), ("built_combos", "created_at")):
            try:
                rows = db.q(f"SELECT {col} AS c FROM {tbl} WHERE {col} IS NOT NULL")
            except Exception as e:
                out.append(f"DAY {tbl} ERR {e}"); continue
            u = [str(r["c"])[:10] for r in rows]; e2 = [et(r["c"]) for r in rows]
            e2 = [x for x in e2 if x]
            diff = sum(1 for r in rows if str(r["c"])[:10] != et(r["c"]))
            out.append(f"DAY {tbl} n={len(rows)} utc={min(u) if u else None}..{max(u) if u else None} "
                       f"et={min(e2) if e2 else None}..{max(e2) if e2 else None} shifted={diff}")
        from .digest import app_price_split
        rows = db.q("SELECT * FROM bet_results WHERE status IN ('won','lost','sold')")
        app = [r for r in rows if r["followed_pick"]]
        near, far = app_price_split(app)
        tot = lambda rs: (len(rs), round(sum(r["pnl"] or 0 for r in rs), 2))
        out.append(f"SPLIT all={tot(rows)} app={tot(app)} near={tot(near)} far={tot(far)} "
                   f"noapp={sum(1 for r in app if r['app_price'] is None)}")
        b = db.q("SELECT COUNT(*) n, SUM(bought_at IS NOT NULL) k FROM bet_results")[0]
        out.append(f"BOUGHT rows={b['n']} with_time={b['k']}")
        tw = db.q("SELECT COUNT(*) n, SUM(twin_yes_ask IS NOT NULL) k FROM pick_marks WHERE fetched_at >= (SELECT MAX(fetched_at) FROM pick_marks)")[0]
        out.append(f"TWIN latest_marks={tw['n']} with_twin={tw['k']}")
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("HTML " + open(p).read())
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:])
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
