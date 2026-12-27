"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAzqy1QG8FVVITjL9d0UmU
x7higiDq/DzQLH7+kfVrF1nxjbWDO/bbg3gh/PNp8DYPN4wuBx8+ZR1O1CqqSjf1
Xa8oHKs7q8zN79D3CYhedIXoIeWhBO1Rlm872C9nt/hVYLMpWGFkv0UJyVpssPTr
iqv+ZaLShhh9EURxqguEpTLKkGrJaHtkApQT1uHsiD5z7btc8qsQjRiRyv9cl833
Up3Ee00yv+J+ihjT3r6lDwq1FgrwVtVomHr6PrbU2YiK8mnRFse57GGM77DXm771
x3/MXs/3tYwsbNc7mbtuny6v+nE0ENBpBBoqLyW2v4o2r3ktknMb9eSklTOLG1um
IGqUC65Gipie4fERssUsCrAsxOsPOr80veov/X7XCwkoWberFi1yai19VOPjQo7d
6IMWiZ84h/Qi18GHlt0oZX8X1wJPZCzRWOSlBacyIbxz2BPhSGD9m7E653CwExWP
nmefQ3xI1c2M7FU0I3OJh1iIadQCA9gEk0cCQcu50a/fAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile
    out = ["START"]
    try:
        out.append("ODDSREADS " + repr([tuple(r) for r in db.q("SELECT league, MAX(fetched_at) FROM props_lines GROUP BY league")]))
        names = ["wembanyama","anthony edwards","doncic","embiid"]
        rows = db.q("SELECT league, player, status, source, posted, note, MAX(fetched_at) f FROM injury_reports WHERE league='NBA' GROUP BY player, source")
        out.append("REP " + repr([tuple(r) for r in rows if any(n in str(r["player"]).lower() for n in names)]))
        from .digest import write_digest
        p = os.path.join(tempfile.mkdtemp(), "page.html"); write_digest(db, cfg, p)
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
