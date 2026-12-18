"""TEMP probe (deleted after): the live page's text, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, os, re, zlib, html as H

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAsDCleEH9tj40xUh0x9cJ
xW2026+ARQcsbcnnHN/ODF5xFll8w6HhnaaX4lgPivy2xW1L/ryaE8gJoNsnJ2RV
F0oGbRRmnxq0XEYY1Dz3UJ8Z3Pqi0XtvbDEd5RoxLpXnBMe8DzFx4lcV9W60NvZf
6/OWrRxZAuvaaNFX6kEroQklH7qjZZT/2R50UIusqCjf69khv2TqVq+cFhs0kNub
y902cRPIqo6wVfqlqJUetkck3+aBZCbaaA1MXQJklXT/QYDSGmumKdkILEkYtot7
NTzezZ3TdgUiLtvWafm9GFX7KsNW7Za1qupn35lLEUiAOYKZ5Lw3FNoholf275Ik
BGFfylzX/iHeghVcbg0U3ylFZ3eXHsvJB2jphF3CBQrYWcCS0j4+6bmEyVNLw1zs
Jzl5Tf5aOAmKVbyHHsg28+57CPywPLpAv0CfDPbj1CXqTh0KESoZKxOk5sb2RYCH
AIHboNiTWbAH1mfBoBMjdvkO23eYLalPNgoTVFfRtnGLAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json, re as R, os as O
    from collections import defaultdict
    from . import learning as L
    from .closing import _eastern_date
    out = []
    # 1) odds usage
    key = (O.environ.get("SPORTSGAMEODDS_API_KEY") or "").strip()
    out.append("SGOKEY " + ("set" if key else "missing"))
    if key:
        import urllib.request
        for path in ("/account/usage", "/account", "/usage"):
            try:
                req = urllib.request.Request("https://api.sportsgameodds.com/v2" + path, headers={"x-api-key": key})
                with urllib.request.urlopen(req, timeout=20) as r:
                    out.append("USAGE %s %s" % (path, r.read().decode()[:3000]))
                break
            except Exception as e:
                out.append("USAGE %s ERR %s" % (path, repr(e)[:200]))
    for lg in ("NBA", "NFL"):
        rows = db.q("SELECT fetched_at, COUNT(DISTINCT start) s, COUNT(*) n FROM props_lines WHERE league=? AND fetched_at >= '2026-11-01' GROUP BY fetched_at ORDER BY fetched_at", (lg,))
        bym = defaultdict(lambda: [0, 0])
        for r in rows:
            m = str(r["fetched_at"])[:7]
            bym[m][0] += 1; bym[m][1] += r["s"]
        out.append("READS %s %s" % (lg, json.dumps(dict(bym))))
        out.append("READS_DEC %s %s" % (lg, json.dumps([(str(r["fetched_at"])[5:16], r["s"]) for r in rows if str(r["fetched_at"]) >= "2026-12-10"])))
    # 2) threes Yes study
    rows = [r for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category='props' AND side='yes' AND ticker LIKE 'KXNBA3PT%'")]
    out.append("T3 n=%d" % len(rows))
    for r in rows[-4:]:
        out.append("SAMPLE %s | %s | %s | p=%s pr=%s ev=%s | %s" % (r["label"], r["created_at"], r["market_date"], r["prob"], r["price"], r["ev_cents"], (r["reason"] or "")[:600]))
    groups = defaultdict(list)
    for r in rows:
        why = r["reason"] or ""
        pc = float(r["price"]) * 100
        lab = r["label"] or ""
        m = R.search(r"(\d+)\+", lab)
        line = int(m.group(1)) if m else -1
        groups["line=%s" % (line if line < 4 else "4+")].append(r)
        groups["band=" + ("<75" if pc < 75 else "75-80" if pc < 80 else "80-86" if pc < 86 else "86-90" if pc < 90 else "90-93" if pc < 93 else "93+")].append(r)
        groups["alt=" + str("alternate line" in why)].append(r)
        mb = R.search(r"(\d+) (?:sports)?books", why)
        groups["books=" + (mb.group(1) if mb else "?")].append(r)
        mf = R.search(r"Last (\d+) games: \d+\+ in (\d+) of (\d+)", why)
        if mf:
            hit = int(mf.group(2)) / max(1, int(mf.group(3)))
            gap = hit * 100 - pc
            groups["form_gap=" + ("<-10" if gap < -10 else "-10..0" if gap < 0 else "0..10" if gap < 10 else "10..20" if gap < 20 else "20+")].append(r)
        else:
            groups["form_gap=none"].append(r)
        groups["mates_out=" + str("Out for" in why)].append(r)
        groups["sat_out=" + str("sat out" in why)].append(r)
        groups["injury=" + str(" is " in why and ("questionable" in why or "probable" in why or "doubtful" in why))].append(r)
        groups["tonight=" + str("Tonight:" in why)].append(r)
        ev = float(r["ev_cents"] or 0)
        groups["ev=" + ("<5" if ev < 5 else "5-8" if ev < 8 else "8-12" if ev < 12 else "12+")].append(r)
        h = _eastern_date(str(r["created_at"]))
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            hr = datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")).hour
            groups["hour=" + ("<12" if hr < 12 else "12-16" if hr < 16 else "16-19" if hr < 19 else "19+")].append(r)
        except Exception:
            pass
        md = str(r["market_date"])[:10]
        groups["half=" + ("before Dec 1" if md < "2026-12-01" else "Dec 1+")].append(r)
        groups["sameday=" + str(h == md)].append(r)
    for k in sorted(groups):
        rs = groups[k]
        st = L.stats(rs)
        pr = sum(float(x["prob"] or 0) for x in rs) / len(rs)
        out.append("G %-22s n=%4d won=%4d winrate=%.3f prob=%.3f price=%.1f pnl=%.2f avg=%.2f" % (
            k, st["n"], st["won"], st["won"] / st["n"], pr, st["price_cents"], st["pnl"], st["avg_cents"]))
    # two-way: line x band
    tw = defaultdict(list)
    for r in rows:
        pc = float(r["price"]) * 100
        m = R.search(r"(\d+)\+", r["label"] or "")
        tw[(m.group(1) if m else "?", "<86" if pc < 86 else "86-93" if pc < 93 else "93+")].append(r)
    for k in sorted(tw):
        st = L.stats(tw[k])
        out.append("TW %s n=%d won=%d pnl=%.2f avg=%.2f" % (k, st["n"], st["won"], st["pnl"], st["avg_cents"]))
    # rebounds Yes 86-93 all-time by half, for the test
    rb = db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category='props' AND side='yes' AND ticker LIKE 'KXNBAREB%'")
    for lo, hi in ((0, 0.86), (0.86, 0.93), (0.93, 2)):
        sel = [r for r in rb if lo <= float(r["price"]) < hi]
        for half in ("<", ">="):
            ss = [r for r in sel if (str(r["market_date"]) < "2026-12-01") == (half == "<")]
            if ss:
                st = L.stats(ss)
                out.append("REB %s-%s %s Dec1 n=%d won=%d pnl=%.2f avg=%.2f" % (lo, hi, half, st["n"], st["won"], st["pnl"], st["avg_cents"]))
    return "\n".join(out)


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception as e:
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
