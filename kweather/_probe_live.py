"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxngWlACAg3nTaD57wI4a
azXldqmnH8vKygGsZBcZlH9z6dB4T/KMcZr38fpfBD3ROqkmwBHrU1FrotDscgsy
LdAWxM4WlhHUSdikGwh1VXv3fCmxCGwMd1GiT4XH2O24V+0i0NX7X3EIzYK1S2k1
LJHglAHR8xDqLSLo+K8V88xLzBUhqaiCJjKuctFDBZsmK7/4gSWzhX56/1b7qFHD
TZ/UgBjDHD/OU1LsNpD4G5kcAs8vJkd4+8uyBoqkminsOrFX/dp2/46xxbsqMZoY
97KTwJkG7OYbpGsV6VPTi9RXFRvW1huhaemyyp8q2puso/4AVufTcRa742nT9YvY
P2otRX2BaSdQh1BGGebkO0Upfo/x/DBIyARVCkJqEc48MZuRV94+bDFiOPYWACTE
qIGjOZ8o3DQFPjtomXlpVEovSG+0ajNgKHwaoiicthFQP1n9G5JUDLrve9Mssg1g
hp854LuDY9macTg/nVWW0sazqkwirWWckNySvxR6mwmZAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, re
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    out = ["START"]
    try:
        from .gameday import game_key
        from .sports import EASTERN
        MON = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
        def tdate(t):
            m = re.match(r"(\d\d)([A-Z]{3})(\d\d)", (t.split("-") + [""])[1])
            if not m: return None
            from datetime import date
            try: return date(2000 + int(m.group(1)), MON[m.group(2)], int(m.group(3)))
            except Exception: return None
        rows = db.q("SELECT ticker, start FROM market_starts")
        bad, games_bad, tot = [], set(), 0
        for r in rows:
            k = game_key(r["ticker"])
            d = tdate(r["ticker"])
            if not k or not d: continue
            tot += 1
            try:
                st = datetime.fromisoformat(str(r["start"]).replace("Z", "+00:00"))
                if st.tzinfo is None: st = st.replace(tzinfo=timezone.utc)
            except Exception: continue
            ed = st.astimezone(EASTERN).date()
            if ed != d:
                bad.append((r["ticker"], str(r["start"])[:16], (ed - d).days)); games_bad.add(k)
        out.append("TOTAL %d BAD %d GAMES %d" % (tot, len(bad), len(games_bad)))
        out.append("BYSERIES " + repr(Counter(t.split("-")[0] for t, _, _ in bad).most_common(10)))
        out.append("BYDIFF " + repr(Counter(dd for _, _, dd in bad)))
        out.append("BYMONTH " + repr(Counter(t.split("-")[1][:5] for t, _, _ in bad).most_common(20)))
        out.append("EX " + repr(bad[-6:]))
        bt = {t for t, _, _ in bad}
        p = db.q("SELECT ticker, side, result, created_at, category FROM picks")
        pb = [r for r in p if r["ticker"] in bt]
        out.append("PICKS_ON_BAD %d results %s" % (len(pb), Counter(r["result"] for r in pb)))
        # picks with no own start in a bad game (would use the game's earliest start)
        own = {r["ticker"] for r in rows}
        pf = [r for r in p if r["ticker"] not in own and game_key(r["ticker"]) in games_bad]
        out.append("PICKS_FALLBACK_BADGAME %d" % len(pf))
        b = db.q("SELECT ticker FROM bet_results")
        bb = [r["ticker"] for r in b if r["ticker"] in bt]
        bf = [r["ticker"] for r in b if r["ticker"] not in own and game_key(r["ticker"] or "") in games_bad]
        out.append("BETS_ON_BAD %d BETS_FALLBACK_BADGAME %d" % (len(bb), len(bf)))
        out.append("PHILAC_BETS_NO_OWN " + repr([r["ticker"] for r in b if "26DEC27PHILAC" in (r["ticker"] or "") and r["ticker"] not in own]))
        out.append("PHILAC_BETS " + repr([r["ticker"] for r in b if "26DEC27PHILAC" in (r["ticker"] or "")]))
    except Exception:
        out.append("ERR " + traceback.format_exc()[-1500:])
    out.append("HTML x")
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
