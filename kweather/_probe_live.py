"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAqATfOBULhtb47gViUwL8
rp3n0N63TjeE7FG+pA3aN7HK4XJpUbWHQBPhnin9OymnQ8P9Ihiz7gOk5z04/ToM
4Dnt5S7KoqZmpIvHn/hnaa+iJpFq2WD3rjM2BIsrYDFhwnp3+MvZ15wu1Ggf8u5p
8pt4gtbcQn3cEBoppZALe968rYjRhIYubjBpO2wEM0hY3bUhONVjBC1LrJwGdVCp
bXv67vyTtySQtpgo2D8eslffzHqV8MWZMRJ307yInIc+5CIjlMkCZnDwyYAYm8kr
OIAxPXsLXFfaq6wLP7wdPsr/csp/ozEX0qkWw/bQOo8Nv9S9aZwd6NGBKQgE7tKg
qBepMrHPz1uWxFYnHreTK1dvOXj3wUNnPoGNJhep3tjieR4vn7Vih+41dZQNy5eD
vgh41Y2l30sQDOystydlyCjWMVtEV/zGQEtF2EMZrdYOTOZ0e6iqQ9MAMZYYOGKq
02M8EUqWJl52DmLfOf8FccsNmveoM2Ys7K8W/jg4UMbBAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback, time, json, re
    from collections import Counter
    from .http import Http
    from .sources.kalshi import KalshiClient
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        k = KalshiClient(Http(cfg), cfg["kalshi"]["base_urls"])
        ser = k._get("/series", {"category": "Sports"}).get("series") or []
        P("NSERIES", len(ser))
        hits = []
        for s in ser:
            t, title = s.get("ticker") or "", s.get("title") or ""
            if re.search(r"spread|total|margin|points scored|over/under|runs scored|goals scored", title + " " + t, re.I) and \
               re.search(r"NBA|NFL|NCAA|college|basketball|football|CFB|CBB", title + " " + t, re.I):
                hits.append((t, title))
        P("HITS", hits)
        now = int(time.time())
        for t, title in hits[:24]:
            try:
                op = k._paged_markets({"series_ticker": t, "status": "open"})
                ev = Counter(m.get("event_ticker") for m in op)
                w = []
                for m in op:
                    a, b = m.get("yes_ask_dollars"), m.get("yes_bid_dollars")
                    try:
                        if a is not None and b is not None and float(b) > 0:
                            w.append(round((float(a) - float(b)) * 100))
                    except Exception:
                        pass
                w.sort()
                st = k._paged_markets({"series_ticker": t, "status": "settled", "min_close_ts": now - 35 * 86400})
                sev = {m.get("event_ticker") for m in st}
                vol = sorted(float(m.get("volume_fp") or m.get("volume") or 0) for m in st)
                sample = op[0] if op else (st[0] if st else {})
                P("SER", t, "|", title, "| open mkts", len(op), "events", len(ev), "| width c med", w[len(w)//2] if w else None,
                  "p25", w[len(w)//4] if w else None, "p75", w[3*len(w)//4] if w else None,
                  "| settled 35d mkts", len(st), "events", len(sev), "| vol med", vol[len(vol)//2] if vol else None,
                  "| sample", sample.get("ticker"), "|", (sample.get("title") or "")[:80], "|", sample.get("yes_sub_title"), "| strike", sample.get("floor_strike"), sample.get("strike_type"))
            except Exception as e:
                P("SERERR", t, str(e)[:150])
        P("GL", [tuple(r) for r in db.q("SELECT league, COUNT(*), MIN(start), MAX(start), SUM(home_spread IS NOT NULL), SUM(total IS NOT NULL) FROM game_lines GROUP BY league")])
        P("SO", [tuple(r) for r in db.q("SELECT league, COUNT(*), MIN(fetched_at), MAX(fetched_at) FROM sports_odds GROUP BY league")])
        P("CC", [tuple(r) for r in db.q("SELECT same_game, COUNT(*), COUNT(DISTINCT ticker), MIN(checked_at), MAX(checked_at) FROM combo_checks GROUP BY same_game")])
    except Exception:
        P("ERR", traceback.format_exc()[-900:])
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
