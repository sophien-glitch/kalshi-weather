"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAybhLFXtcAycv4kQGV8XN
QRfHCOUYVhSMeAu9vAKFw9SzV7KL+Dlmm8aCC+iuHBgT3CACrfS3vZkuND+sS20L
FGSn4+rt0iXZYIJTjV8/Aur1c7LlUpMadglLjutZ8FSj66eO0kEoeVzec0DGnSv0
d6QDOuM9XwLnBPeWeHRQLk3eAEClNLGKUu650DUp6myigOh7Jp8cVs/bt/DvqZMX
jyN45AY5Hy3BeD9IjQDQPlL2eulAz0Ar8/B7GoDtSNOrUTWc88W96kzWbGulk4VE
C7+2zfNepwZ80VrkrfFYwsfzbvd8M+vzWqKi3zkFRETHd6EhpAYtAhdQ7UMFMrCw
Ia43rgq94kvxa8DjZ3QyDdMomOJiPmSO+5/BOuGTMJJcYX8x889jg577XvNMZ5kN
lhAbfrX35saKHhf1fdejUeAxbzQV2ZjpCfEqKdLhO2WdawTUxAgkDIT1ANVQbOnd
yyO+VSG0iArwjOmKZyzuahCtwsjzwinHepZv8jTFYi5vAgMBAAE=
-----END PUBLIC KEY-----
"""

def _start_study(db, cfg):
    from datetime import datetime, timezone, timedelta
    from collections import Counter
    from . import closing
    from .digest import cap_likely, is_hidden
    out = []
    try:
        closing.use_db(db)
    except Exception:
        pass
    def ts(s):
        if not s: return None
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
    runs = db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-28T18:45' ORDER BY id")
    tot = Counter(); worst = []
    for r in runs:
        rt = ts(r["started_at"])
        rows = db.q("SELECT * FROM evaluations WHERE run_id=? AND flagged=2 ORDER BY prob DESC, ev_cents DESC", (r["id"],))
        if not rows: continue
        kept, more = cap_likely(rows, cfg, {}, 8)
        if more <= 0: continue
        tot["runs_over8"] += 1
        st_build = [n for n in kept if starts.get(n["ticker"]) and starts[n["ticker"]] <= rt]
        soon = [n for n in kept if starts.get(n["ticker"]) and rt < starts[n["ticker"]] <= rt + timedelta(minutes=60)]
        if st_build: tot["runs_with_started_in_8"] += 1; tot["started_slots"] += len(st_build)
        if soon: tot["runs_with_start_within_60m"] += 1; tot["soon_slots"] += len(soon)
        if st_build:
            # what the started ones kept out: the next eligible picks whose game hadn't started
            elig = [n for n in rows if not is_hidden(n, cfg) and not closing.practice_only(n, cfg)]
            nxt = [n for n in elig[8:] if not (starts.get(n["ticker"]) and starts[n["ticker"]] <= rt)][:len(st_build)]
            worst.append((len(st_build), r["started_at"], more, [n["label"] for n in st_build][:4], [(n["label"], round(n["prob"], 3), n["price"]) for n in nxt]))
    out.append("STARTSTUDY " + str(dict(tot)) + " runs_checked=" + str(len(runs)))
    worst.sort(key=lambda x: -x[0])
    for w in worst[:12]:
        out.append("STARTED_IN_8 " + str(w))
    return "\n".join(out)
def _summary(db, cfg):
    import traceback
    try:
        return _start_study(db, cfg)
    except Exception:
        return "ERR " + traceback.format_exc()[-1500:]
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
