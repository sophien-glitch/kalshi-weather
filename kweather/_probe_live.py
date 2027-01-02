"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxC9kSlZ8R6pn9SF5TSOO
HthLffLjFZr3E48zPFqa2dDappRzMPOvmxalWBrG20Uxu1x6WhijfQzKL1ufZ9sG
/zDbrnuqGDXXyK5zt9UeyBSYVeaq/CAvp6Dds7ZfCUhkt1irzZ2dvWVaIgKcquX2
XqTHJtadR8WJih7lEieO9AHnRPYb9WrN3BfMWBA8mgaXq+5wJEgA+94zPgH85j7Q
tDUZKN1fp3s5e18iKEf2Ovi2fbDhxOceZ+gQdw8QpVP/ttfVYhQOW1JUwU7hiksV
RLvemIeYIX8Fclny5cbuxnW9/4d7CzwbSX46JHDZ0MPGYE2uul46p+k864to3dpo
VPlPZR2o0pgNJip+F2hP6NoII+iVyuH6WSa9fWzLt82hHqBkNWKK2XlzpgApb1Yu
DJL2fP9dkDM64q07Qcn9LZK1ZjIZsi/UJKptmJ/Vz9FUTh6rV2hCaplD7Spbev5X
pD7dtrP5YxjR2Yi3srBQ7a2awH5fwM61/4LEtVmEjgqdAgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import traceback
    from collections import defaultdict
    from datetime import datetime, timezone, timedelta
    from .digest import _game_day
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        rows = [dict(r) for r in db.q("SELECT * FROM bet_results")]
        fin = [r for r in rows if r["status"] in ("won", "lost", "sold")]
        byday = defaultdict(lambda: [0, 0.0, 0.0])
        for r in fin:
            d = _game_day(r); x = byday[d]; x[0] += 1; x[1] += r["pnl"] or 0; x[2] += r["fees"] or 0
        for d in sorted(byday):
            if d >= "2026-12-26": P("DAY", d, byday[d][0], "%+.2f" % byday[d][1], "fees=%.2f" % byday[d][2])
        ex = [r for r in fin if _game_day(r) != "2027-01-01"]
        P("EXCL_JAN1", len(ex), "%+.2f" % sum(r["pnl"] or 0 for r in ex))
        P("EXCL_JAN1_own", "%+.2f" % sum(r["pnl"] or 0 for r in ex if not r["followed_pick"]), "app", "%+.2f" % sum(r["pnl"] or 0 for r in ex if r["followed_pick"]))
        # bets with game day after Jan 1
        for r in fin:
            if _game_day(r) > "2027-01-01":
                P("LATER", _game_day(r), r["label"], r["status"], r["pnl"], r["bought_at"])
        # loss-only sums for Jan 1
        j = [r for r in fin if _game_day(r) == "2027-01-01"]
        P("JAN1_losses", "%+.2f" % sum(r["pnl"] for r in j if (r["pnl"] or 0) < 0), "wins", "%+.2f" % sum(r["pnl"] for r in j if (r["pnl"] or 0) > 0), "fees", "%.2f" % sum(r["fees"] or 0 for r in j), "staked", "%.2f" % sum((r["price"] or 0) * (r["contracts"] or 0) for r in j))
        # clock time: bought on Jan 1 ET
        E = timezone(timedelta(hours=-5))
        def et(s):
            try:
                t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
                return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(E).date().isoformat()
            except Exception:
                return None
        b = [r for r in fin if et(r["bought_at"]) == "2027-01-01"]
        P("BOUGHT_JAN1_ET", len(b), "%+.2f" % sum(r["pnl"] or 0 for r in b))
        # Dec 31 game-day bets on late games (start at or after 9 PM ET Dec 31)
        starts = {r["ticker"]: r["start"] for r in db.q("SELECT ticker, start FROM market_starts")}
        late = []
        for r in fin:
            if _game_day(r) == "2026-12-31":
                st = starts.get(r["ticker"]) or starts.get(str(r["ticker"]).replace("PROT-", "-", 1))
                late.append((st, r))
        lt = [(s, r) for s, r in late if s and s >= "2027-01-01T02:00"]
        P("DEC31_LATE_START_9PM_ET", len(lt), "%+.2f" % sum(r["pnl"] or 0 for s, r in lt), "no_start", sum(1 for s, r in late if not s))
        # bets with no game day or odd day
        P("NOGAMEDAY", sum(1 for r in fin if not _game_day(r)))
        # changes: bets whose pnl differs from price math (fees changed?)
        P("COUNT_ALL", len(fin), "%+.2f" % sum(r["pnl"] or 0 for r in fin))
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
