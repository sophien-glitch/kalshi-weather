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
    import json
    from collections import Counter, defaultdict
    from . import learning as L
    from .closing import _eastern_date
    out = []
    rows = db.q("SELECT * FROM picks WHERE market_date >= '2026-12-06' ORDER BY market_date")
    byday = defaultdict(list)
    for r in rows:
        byday[str(r["market_date"])[:10]].append(r)
    for d in sorted(byday):
        rs = byday[d]
        why = Counter(); bn = Counter(); modes = Counter(); res = Counter(); bnres = Counter(); bnrows = []
        for r in rs:
            w = L.practice_reason(r, cfg)
            modes[r["mode"]] += 1
            res[r["result"]] += 1
            if w is None:
                bn[L.kind_name(L.health_kind(r))] += 1
                bnres[r["result"]] += 1
                if r["result"] in ("won", "lost") and r["price"] is not None:
                    bnrows.append(r)
            else:
                why[w] += 1
        out.append("DAY %s total=%d betnow=%d modes=%s res=%s bnres=%s bnpnl=%.2f" % (d, len(rs), sum(bn.values()), dict(modes), dict(res), dict(bnres), L.stats(bnrows)["pnl"] if bnrows else 0.0))
        out.append("  BN " + json.dumps(dict(bn)))
        out.append("  WHY " + json.dumps(dict(why.most_common())))
    # created-at ET day of picks (when recs appeared)
    c = Counter(); cb = Counter()
    for r in db.q("SELECT * FROM picks WHERE created_at >= '2026-12-08'"):
        d = _eastern_date(str(r["created_at"])) or str(r["created_at"])[:10]
        c[d] += 1
        if L.practice_reason(r, cfg) is None:
            cb[d] += 1
    out.append("CREATED " + json.dumps(sorted(c.items())) + " BN " + json.dumps(sorted(cb.items())))
    kh = L.kind_health(db, cfg)
    for k, st in sorted(kh.items(), key=lambda x: -x[1]["n"]):
        ko = st.get("kept_off") or {}
        out.append("KH %s | live=%s n=%s days=%s/%s pnl=%.2f avg=%.2f label=%s next=%s level=%s span=%s keptoff_n=%s keptoff_pnl=%s" % (
            st["name"], st["live"], st["n"], st.get("days"), st.get("need_days"), st.get("pnl", 0), st.get("avg_cents", 0),
            st["label"], st.get("next"), st.get("level"), st.get("span"), ko.get("n"), round(ko.get("pnl", 0), 2) if ko else None))
    ps = L.practice_summary(db, cfg)
    for k in ("live", "practice", "all", "ever"):
        v = ps[k]; out.append("PS %s n=%s pnl=%.2f avg=%.2f" % (k, v.get("n"), v.get("pnl", 0), v.get("avg_cents", 0)))
    for k, st in sorted(ps["groups"].items(), key=lambda x: -x[1]["n"]):
        out.append("GR %s | n=%s days=%s/%s pnl=%.2f avg=%.2f label=%s next=%s level=%s add7=%s span=%s" % (
            k, st["n"], st.get("days"), st.get("need_days"), st.get("pnl", 0), st.get("avg_cents", 0), st["label"],
            st.get("next"), st.get("level"), st.get("add7"), st.get("span")))
    # price bands for game winners and for every finished pick by kind, last 30 days
    band = defaultdict(list)
    for r in db.q("SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND market_date >= '2026-11-15'"):
        k = L.kind_name(L.health_kind(r))
        pc = float(r["price"]) * 100
        b = "<40" if pc < 40 else "40-60" if pc < 60 else "60-75" if pc < 75 else "75-86" if pc < 86 else "86-93" if pc < 93 else "93+"
        band[(k, b)].append(r)
    for (k, b), rs in sorted(band.items()):
        if len(rs) >= 8:
            st = L.stats(rs)
            out.append("BAND %s | %s n=%d won=%d pnl=%.2f" % (k, b, st["n"], st["won"], st["pnl"]))
    try:
        from . import ingame_fav
        out.append("INGAME " + json.dumps(ingame_fav.stats(db), default=str))
    except Exception as e:
        out.append("INGAME ERR " + repr(e))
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
