"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAlQoOsh8BYcd1tlGu/cpD
9Q/KGDokZWs0n1Si7OczywpRgxOL4wDviztE9FGlbsHBjSXh6mDorhGy5PZylfTG
ZdTyJC1JlLloVROJcC9i4InlAdvZ/cKzAykEo7SS9bcXnO2WM7Bni/pMmeKgHugv
yhpe9v35nwi+zw02LqZDnSl9jRPO5Qb4gYZjiqCJoPY2eSjhB/KlWpO/osTCcv9k
aon7KyftI89BuSltjyi0nrkAPduPgEQcYZickPnNRa4pq8ivWJsxSQc1Lhhi3eGa
d399ueOv1/mLkEp4K8UiD/hShYtwMKQX5hNjyVcdPJlPR/NrWCFkQGVZZoheYF0D
05i7Cva2WIxpydJ/SCSuObPTZ+q5LJ+MOpuNs6r+yXS+R7I+snmyYv4a4wzpc5d+
V6z4EkzMPQIAgHADEL4OUC8cSvaFRVtactbaUjJGSSuhkQqok3yz9ejnrTgaG27o
quLiKxXSLfG64Coi/KRGobBt967VposlyScC8tWcaVOdAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from .sources import espn
    from .sources.http import Http
    out = []
    http = Http("kalshi-weather study")
    for sport, date, grp in (("basketball/nba", "20261225", None), ("football/nfl", "20261225", None),
                             ("hockey/nhl", "20261223", None),
                             ("basketball/mens-college-basketball", "20261222", "50"),
                             ("football/college-football", "20261226", "80")):
        try:
            p = {"dates": date, "limit": 400}
            if grp: p["groups"] = grp
            b = espn.scoreboard(http, sport, **p)
            ev = [e for e in b.get("events") or [] if (e.get("status") or {}).get("type", {}).get("completed")]
            if not ev:
                out.append(f"{sport} no finished games on {date}"); continue
            e = ev[0]
            s = espn.summary(http, sport, e["id"])
            plays = list(s.get("plays") or [])
            for d in ((s.get("drives") or {}).get("previous") or []):
                plays += d.get("plays") or []
            wc = [p for p in plays if p.get("wallclock")]
            sc = [p for p in wc if p.get("homeScore") is not None and p.get("awayScore") is not None]
            ex = sc[len(sc)//2] if sc else (plays[len(plays)//2] if plays else {})
            out.append(f"{sport} event={e['id']} start={e.get('date')} keys={sorted(s.keys())[:14]} plays={len(plays)} "
                       f"wallclock={len(wc)} with_score={len(sc)} first={wc[0].get('wallclock') if wc else None} "
                       f"last={wc[-1].get('wallclock') if wc else None} sample_keys={sorted(ex.keys())[:20]} "
                       f"sample={ {k: ex.get(k) for k in ('wallclock','homeScore','awayScore','period','clock')} }")
        except Exception:
            out.append(f"{sport} ERR " + traceback.format_exc()[-300:])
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
