"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA0IOAAYkVg+dwJLjkuOkD
9AOlEazUVP27z2r/WAfXSF/ri80vRNdlZuH+aBomdVA+3enICoeKSuue36EZc+hL
RfwyPdO0ckUZD3ggzMcJ4YOsTi0LnFeADxuCMYJVwvYasfCTfM99fLPtnUyedV7z
L2jmIZkfyS+zLSTaPwpJWzMpCsIQdP+DevyMuyLVoYGaF/x1qPmIY8GjaZr8OFHI
O3NAXBYpiW9tz/qKVWQ9ZMrJP/0/88wczj0eQUVzcC9yBEFGyyGV0VSyHkFdicr/
mHcxxzbY53MsgdOFosQlNPvMMWb6kFVkw3PZM19L2d2Nj4CJnzaG8oJO5HUequ7Q
zyh0ZIfjiXN5r1uHAJENwXV+GKTnS7asEx6z0U3IbYcqnBXAqin94FbXtgwKrW9j
kVOgB8LuFcpiNjJ3CtxmXh5jV8BrpTCWfU+EQF5RXxTaPJOjEJh/turQVmLx/njF
1yzMjFbKvX2Obnmvsn5oLpymb2ViURoe3CFZI+uVBPQDAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json, sqlite3
    out = ["START"]
    try:
        from . import counting
        from .storage import DB
        mem = sqlite3.connect(":memory:"); db.conn.backup(mem); mem.row_factory = sqlite3.Row
        d2 = DB(":memory:"); d2.conn = mem
        snap = lambda d: ([tuple(r) for r in d.q("SELECT id, rule_set FROM picks ORDER BY id")],
                          [tuple(r) for r in d.q("SELECT * FROM exec_test ORDER BY id")] if d.q("SELECT name FROM sqlite_master WHERE name='exec_test'") else [])
        tags0, ex0 = snap(d2)
        before = {r["id"]: (r["price"], r["pnl_dollars"], r["result"]) for r in d2.q("SELECT id, price, pnl_dollars, result FROM picks")}
        counting._cols(d2)
        starts = {r["ticker"]: r["start"] for r in d2.q("SELECT ticker, start FROM market_starts")}
        n_watch = counting._promote_watch(d2, cfg, starts)
        tags1, ex1 = snap(d2)
        after = {r["id"]: (r["price"], r["pnl_dollars"], r["result"]) for r in d2.q("SELECT id, price, pnl_dollars, result FROM picks")}
        ch = [k for k in after if after[k] != before.get(k)]
        cand = d2.q("""SELECT COUNT(*) n FROM picks WHERE rule_set IS NOT NULL AND tier IN ('edge','eight') AND reason LIKE 'Thin-day pick.%'""")[0]["n"]
        tagged = d2.q("SELECT COUNT(*) n FROM picks WHERE rule_set IS NOT NULL")[0]["n"]
        out.append("DRY " + json.dumps({"watch_moved": n_watch, "picks_changed": len(ch), "candidates": cand, "tagged_picks": tagged,
            "rule_set_same": tags0 == tags1, "exec_test_rows": len(ex0), "exec_test_same": ex0 == ex1,
            "untagged_changed": sum(1 for k in ch if d2.q("SELECT rule_set FROM picks WHERE id=?", (k,))[0]["rule_set"] is None),
            "price_moves_c": [round((before[k][0] - after[k][0]) * 100) for k in ch][:20],
            "settled_changed": sum(1 for k in ch if before[k][2] in ("won", "lost"))}))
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
