"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoWEX4IsCRMfw1dVx7ESf
WTnTl/gIzamr0b836bYQQttW/ZoJgOCB6psG4RExZ9np7rcHe0ZvEB2oCw82LjsF
ff2Tqkh6FAT3wC3sS7EekW/v7yxROQkJicUdQ4iQNUBYQf7gzWyvF5LB9Xvw+jTh
+JZdi+k0DIcI8ALKDkLh2SVOW0kUVbO2GpRNXCCShjmWFmcLRzYJnPpKdQ327cq4
PwywbT8P8mPRhQ133pMldxBEbkCdl9BT24WIMSFTMY2dAXb5QJK7eDlLlz5QxTuB
yS9SSJw9RonTB1Ai+W9IOr5vcsqPQcJnclsQjt8PCZqJgUmh4C9plAMpMy7UZCl8
zE7Z9oUDvTIbWiX/YUSDLpsyy/zjETu3YC0sjjbD+e5cnCYIX+1lNXrOFojugmR3
5cKgbON5NNJG7VTGH4m4Knx/Y2bWtsoSjW9mjgxGGqp1tVk/nGpbcLtDjdGavQGj
Urems5KBCkYLZ5PaPCywTpz/lQ4jUuejI1wxENdKG2eJAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile, json
    out = ["START"]
    try:
        r = db.q("SELECT COUNT(*) n, SUM(rule_set IS NOT NULL) t, SUM(rule_set IS NOT NULL AND tier='smaller') s FROM picks")[0]
        out.append(f"TAG picks={r['n']} tagged={r['t']} tagged_small={r['s']}")
        x = db.q("SELECT COUNT(*) n, SUM(graded_at IS NOT NULL) g FROM exec_test")[0]
        out.append(f"EXEC rows={x['n']} graded={x['g']}")
        for e in db.q("SELECT kind, ask, post_price, post_fee, fee_type, start_at FROM exec_test ORDER BY id LIMIT 12"):
            out.append("EXECROW " + json.dumps(dict(e)))
        from .gameday import load
        d = load(db) or {}
        out.append(f"GD bets={len(d.get('bets') or [])} watch={len(d.get('watch') or []) if 'watch' in d else 'none'} "
                   f"wgames={len(d.get('wgames') or [])} games={len(d.get('games') or [])}")
        for w in d.get("watch") or []:
            out.append("WATCH " + json.dumps({k: w.get(k) for k in ("tk", "side", "player", "stat", "line", "price", "game")}))
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        out.append("HTML " + open(p).read())
    except Exception:
        out.append("ERR " + traceback.format_exc()[-900:]); out.append("HTML x")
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
