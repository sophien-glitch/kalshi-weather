"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAk3TCGHAY+Kx4nNDcPA7F
xbzaxx/hmHHOhgx/cV5aa86omlsghDDo+VSfIuG9/fveSoLMLEff2P4r1W5jKOVC
FAbBz/9nvk17WNwZZBXKgXP/tFgLnEwHUxLljHVAwKu6UN6uzypGpxBS/wVpJ2Sm
YERjgJ3X21jBLvMZjE/0y+Q7yoyxHko1wtLknwjvquHI6OKx3XD6FSElXva1UZUa
IQ6OE8o45Y7rX+EbnZmbBWj6kkjPJC/JaJnHpG73pwkMq2UhOw5Hk2gGdPtXV38y
xXYCXLXq5oS7M5rwryE+Wr4Kznov3JiNO8IZR4M4ox/GMeJOaI9X1YOIr6sL4sJS
h2FMCWYXd/VeWXnkArPJReVhU5xVdeGg8H7irndf0QqJQCI+X4yjYmdp4f8atVVE
3eou5iBZQ93fwCApw9ktLKaKbGlHKXFmanKFJYz+1Gi/Jv1UOyZi0EV75PwQ9Z8C
aGVo38/lue9RWjg7PErt0WFA47NhfDX4ar4UaLhLoo93AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import json, math, re, traceback
    from collections import defaultdict, Counter
    from datetime import datetime, timedelta
    from .sources.sgo import norm_name
    from .learning import _pnl, _cost, on_bet_now
    out = []
    def P(*a): out.append(" ".join(str(x) for x in a))
    STATKEY = {"receiving_yards": ("rec",), "rushing_yards": ("rush",), "passing_yards": ("pass",)}
    def pick_key(stats, stat):
        tok = STATKEY[stat][0]
        for k in stats:
            kl = k.lower()
            if tok in kl and ("yd" in kl or "yard" in kl) and not any(b in kl for b in ("long", "avg", "att", "per", "lng")):
                return k
        return None
    try:
        sample = db.q("SELECT stats FROM player_games WHERE league LIKE '%NFL%' AND played=1 LIMIT 1")
        keys = list(json.loads(sample[0]["stats"]).keys()) if sample else []
        P("STATKEYS", keys[:40])
        res = {}
        for r in db.q("SELECT norm, player, game_date, stats FROM player_games WHERE league LIKE '%NFL%' AND played=1"):
            try:
                st = json.loads(r["stats"] or "{}")
            except ValueError:
                continue
            nm = r["norm"] or norm_name(r["player"])
            for stat in STATKEY:
                k = pick_key(st, stat)
                if k is not None:
                    try:
                        res[(nm, stat, str(r["game_date"])[:10])] = float(st[k])
                    except (TypeError, ValueError):
                        pass
        P("RESULTS", len(res))
        # all saved lines: (player, stat, line, start) -> reads
        lines = defaultdict(list)
        for r in db.q("SELECT fetched_at, player, stat, line, p_over, books, start, alt FROM props_lines WHERE league='NFL' AND start IS NOT NULL"):
            if r["fetched_at"] < r["start"]:
                lines[(norm_name(r["player"]), r["stat"], r["line"], r["start"])].append((r["fetched_at"], r["p_over"], r["alt"]))
        def gday(start):
            d = datetime.fromisoformat(start.replace("Z", "+00:00")) - timedelta(hours=5)
            return str(d.date())
        def outcome(nm, stat, line, start):
            for dd in (gday(start), str(datetime.fromisoformat(gday(start)).date() + timedelta(days=1)), str(datetime.fromisoformat(gday(start)).date() - timedelta(days=1))):
                v = res.get((nm, stat, dd))
                if v is not None:
                    return 1.0 if v > line else 0.0
            return None
        def clustered(items):
            # items: (game, resid, n) -> z with games linked
            by = defaultdict(float); n = 0; s = 0.0
            for gm, rr in items:
                by[gm] += rr; s += rr; n += 1
            var = sum(v * v for v in by.values())
            return n, len(by), s / n if n else 0, (s / math.sqrt(var) if var > 0 else 0)
        buckets = defaultdict(list); matched = 0; tot = 0
        for (nm, stat, line, start), rd in lines.items():
            rd.sort()
            if len(rd) < 2:
                continue
            tot += 1
            o = outcome(nm, stat, line, start)
            if o is None:
                continue
            matched += 1
            p0, pl = rd[0][1], rd[-1][1]
            mv = pl - p0
            b = "over+3" if mv >= .03 else ("under+3" if mv <= -.03 else "flat")
            game = start[:13]
            # resid vs last read: does the side the odds moved toward beat the last odds?
            side_res = (o - pl) if mv >= 0 else (pl - o)
            buckets[("all", b)].append((game, o - pl))
            buckets[("all-first", b)].append((game, o - p0))
            if b != "flat":
                buckets[("toward-move", stat)].append((game, side_res))
                buckets[("toward-move", "all")].append((game, side_res))
        P("LINES with 2+ reads", tot, "matched to results", matched)
        for k in sorted(buckets):
            n, g, m, z = clustered(buckets[k])
            P("A", k, "n=%d games=%d mean_resid=%+.3f z_games=%+.2f" % (n, g, m, z))
        # picks
        rows = db.q("""SELECT * FROM picks WHERE result IN ('won','lost') AND price IS NOT NULL AND category='props'
                       AND (ticker LIKE 'KXNFLPASSYDS-%' OR ticker LIKE 'KXNFLRSHYDS-%' OR ticker LIKE 'KXNFLRECYDS-%')""")
        sname = {"KXNFLPASSYDS": "passing_yards", "KXNFLRSHYDS": "rushing_yards", "KXNFLRECYDS": "receiving_yards"}
        idx = defaultdict(list)
        for (nm, stat, line, start), rd in lines.items():
            idx[(nm, stat, line)].append((start, sorted(rd)))
        pb = defaultdict(list); pm = Counter()
        for r in rows:
            lab = str(r["label"] or ""); why = str(r["reason"] or "")
            if pm["shown"] < 2:
                pm["shown"] += 1; P("LABEL", lab[:80], "|", why[-160:])
            m = (re.search(r"On Kalshi it's \"(.+?): (\d+)\+", why) or re.search(r"\), ([A-Z][\w\.'\- ]+?) (?:stays under|gets|gains|has|throws|runs|catches) (\d+)", why)
                 or re.match(r"(.+?):\s*(\d+)\+", lab))
            if not m:
                pm["nolabel"] += 1; continue
            nm, n = norm_name(m.group(1)), int(m.group(2))
            stat = sname[r["ticker"].split("-")[0]]
            cand = idx.get((nm, stat, n - 0.5))
            if not cand:
                pm["no saved line"] += 1; continue
            start, rd = cand[0]
            before = [x for x in rd if x[0] <= r["created_at"]]
            after = [x for x in rd if x[0] > r["created_at"]]
            game = r["ticker"].split("-")[1]
            if len(before) < 2:
                pm["one read before pick"] += 1
            else:
                pm["movement known"] += 1
                mv = before[-1][1] - before[0][1]
                tow = mv if r["side"] == "yes" else -mv
                b = "toward" if tow >= .02 else ("away" if tow <= -.02 else "flat")
                for k in (("pre", b, r["side"]), ("pre", b, r["side"], stat), ("pre", b, "both")):
                    pb[k].append(r)
            if after:
                mv2 = after[-1][1] - (before[-1][1] if before else after[0][1])
                tow2 = mv2 if r["side"] == "yes" else -mv2
                b2 = "toward" if tow2 >= .02 else ("away" if tow2 <= -.02 else "flat")
                pb[("post", b2, r["side"])].append(r)
        P("PICK MATCH", pm.most_common())
        for k in sorted(pb):
            rs = pb[k]
            items = [(x["ticker"].split("-")[1], (1.0 if x["result"] == "won" else 0.0) - _cost(x)) for x in rs]
            n, g, m, z = clustered(items)
            P("B", k, "n=%d games=%d won=%d exp=%.1f pnl=%+.2f z_games=%+.2f" % (n, g, sum(x["result"] == "won" for x in rs), sum(_cost(x) for x in rs), sum(_pnl(x) for x in rs), z))
    except Exception:
        P("ERR", traceback.format_exc()[-1200:])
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
