"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4lpT7JkdfUkkBn+ao3un
r0N7NXCIv/6j/Ghf5Fx6KbQLiU346JB4T3aLqBgr5v1CXVDirWJNMORnd6SVdZ7/
NasEhNNjg7mwg4dsBQBi3YsYk0vY2SYMCNlrKHd/3c+S8rAX3dhqtZ8RRC2ToIEs
nV9NEJoz272/CpY6BAnbh6LPBcupxcRxqi0tyHG/DguLmEhvPZWEfOOnIXAMFPIB
Yu7Af+U9Z5WI5jFWn/Mnbb1Qws7FkdctxwvEvJI1h+X3p5E0AVvW80bpJzvPpUCD
2F47CV8/9+ZDSk9so0NJYVANLVNMz0ZXCzPSVB8t9dK72Bvmvos9jJ+BdZ1gAQHk
3mzZ+WrDzgPuTj6yqrSH7aHnKdmS/nogJvXBdO8Ob7FzzRGS4uMzwPRpkiLqUp0S
Sn7mV2Fvcl3a27RK/x8AyRP3BtvLULn6pApjLGaJM7KAFZfgt3TKTUnebK4YA0+d
4/F3yV+nSHAEw3R2ONMQswgoK/Oy5o8is0KxgEEexRV9AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, os, tempfile
    out = ["START"]
    try:
        out.append("ODDSREADS " + repr([tuple(r) for r in db.q("SELECT league, MAX(fetched_at) FROM props_lines GROUP BY league")]))
        names = ["robinson","london","irving","maye","shough","gilgeous","edwards","wembanyama","doncic","embiid"]
        rows = db.q("SELECT league, norm, first_seen FROM injury_seen")
        out.append("SEEN " + repr([tuple(r) for r in rows if any(n in r["norm"] for n in names)]))
        rows = db.q("SELECT league, player, status, MIN(fetched_at) f FROM injury_reports WHERE fetched_at>'2026-12-24' GROUP BY league, player, status")
        out.append("REP " + repr([tuple(r) for r in rows if any(n in str(r["player"]).lower() for n in names)]))
        rows = db.q("""SELECT ticker, side, flagged, skip_reason, substr(reason, -160) r, MAX(evaluated_at) t FROM evaluations
                      WHERE evaluated_at>'2026-12-27T08' AND market_date>='2026-12-27' AND (skip_reason LIKE '%teammate%' OR reason LIKE '%ruled out%' OR reason LIKE '%Out for%')
                      GROUP BY ticker, side ORDER BY ticker""")
        out.append("TM " + repr([tuple(r) for r in rows][:60]))
        out.append("TMN %d" % len(rows))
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
