"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAn7lUr/CqWtLpwSeIc8Q5
KZ8BOf8J/FW4Kbn/ooDO7WAQTCbxXEi68bGcqCg/3+FIHenI3vjHzzGZ//muZ9ib
2kQtyNyeZsC+x+HpmTOi1Xf4W/qn3+AyLKLXk7pwoc+hh4Bpbk6hb3jsKbOjYg1h
UneJStxCKQuQPc7FabMG2Y4amPPCmtvINCZ4duT5XslzV4e68TWoz/qI+8a+gjOY
cF54iWt4ykzh9elCr7mr8ucJ5fsTTaFuMPZTuEMMzeMsO7iiQ54lhgMg0H4f6i/F
4/TRbx/+8J3Qe0fdQfcZROOBXIuFdWGgIX7fJfC6VHDsMzfEhyKYnvVodjO04s7K
o/+eN1SPOI9f8D03hXUSLIa9HmTv1ux7lXStR8ZzyAhFM8X4iwc9NQRT43BHeJkO
SS9JU2XDVavFmTG0/lTH4uQDzGXURhZt9ir8hS4tLHzhMisrW5Agi9ya5GoABBnr
GDmV0bQh0/mkw6yG483CKVqiY47V+FSpZGHgD1ZKTbVbAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, json, os, re, tempfile
    out = ["START"]
    try:
        from .digest import write_digest
        from .gameday import load
        p = os.path.join(tempfile.mkdtemp(), "page.html")
        write_digest(db, cfg, p)
        h = open(p).read()
        seg = re.findall(r"data-v='(now|have|skip)'[^>]*><b>(\d+)</b><span>([^<]+)</span>", h)
        out.append("SEG " + json.dumps(seg))
        out.append("WORDS " + json.dumps({w: h.count(w) for w in ("Skipped", "Missed", "Nothing missed", "Don&#x27;t buy now", ">Skip<",
            "less than a pick needs", "You didn&#x27;t bet", "You skipped", "Dropped off", "Waiting for score")}))
        m = re.findall(r"<span class='edge le'>(Missed:[^<]*|Off Bet now:[^<]*)</span>", h)
        out.append("REASONS " + json.dumps(m[:12]))
        dn = re.findall(r"<p class='sub dropnote'>([^<]*)</p>", h)
        out.append("DROPNOTE " + json.dumps(dn))
        d = load(db) or {}
        out.append("WATCH " + json.dumps([[w.get("label"), w.get("moved")] for w in d.get("watch") or []]) + " built " + str(d.get("built_at")))
        try:
            out.append("SHOWN " + json.dumps([dict(r) for r in db.q("SELECT * FROM watch_shown")]))
        except Exception as e:
            out.append("SHOWN err " + str(e))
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
