"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA79HupPqhTYa8Jb3XZy2R
h00agRnPCSikHH27Jy6DjSnEcYM0xy7vxYega2k2Y4fA44/0FF0DC2dxWW9T4bXI
mO91FJLqSMVHvwypEqS9mROLeJ1CY2bYQOnBbO6WjIjvaeajBi9RQOTFOg7zhq+M
4ow4g2/pNrKRYALcYELdip7AMXhRm+B0nKK1GRpP1IA6jRWFpXVzmXy7WDOhMsB1
ud0Wx3S7UgEDahthhZbc9HprbVHlj0QntSmIUaPiM0Rmf+lZHjuWBWg4li8KlIY5
R3dSAhbDIrFksazXZ1yb38pv6M+RATYuyFijs6wLkSnGDa3y/97xfKLsQ5n1prNE
x958J+DKK0wwKhNhWretxZRmG/Exnd/d2hku7Qe5alpmRNOxULieumzeTxxXzf4u
NYkOWMYCmNvFAg05GKqxkJpKs+SiWjA/DV19/Yejva8Ot+Uga/rDqies+kdDYzaA
eq3UD9GbSRv6WzrEci0UQ3BbvRd9x0hs0RwrC2TX25DNAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    from . import digest, closing
    out = []
    rid = db.q("SELECT MAX(id) m FROM runs")[0]["m"]
    mine = digest.my_positions(db)
    rows = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=2 ORDER BY prob DESC, ev_cents DESC", (rid,))
    i = 0
    for n in rows:
        if digest.is_hidden(n, cfg) or digest._have(mine or {}, n) or closing.practice_only(n, cfg):
            continue
        i += 1
        out.append("ELIG %d %s %s %.2f %.2f" % (i, (n["label"] or "")[:90], n["side"], n["prob"], n["price"]))
    for n in db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged>0 AND label LIKE '%Cleveland at Charlotte%'", (rid,)):
        why = None
        try:
            why = closing.practice_only(n, cfg)
        except Exception as e:
            why = str(e)
        out.append("CLECHA %s %s f=%s %.2f %.2f practice=%s hidden=%s" % ((n["label"] or "")[:70], n["side"], n["flagged"], n["prob"], n["price"], why, digest.is_hidden(n, cfg)))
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
