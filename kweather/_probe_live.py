"""TEMP probe (deleted after): last night's results, encrypted with a one-time public key,
so only ciphertext reaches the public log."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAiy6B9XhFjy65lziZ6pvD
1bntOtShQH1tU+Dxr8km2ZeNbP00C3xla3tzpYNC8mQ1TgjxFXZHDccpGFPk9vvA
ZFEUAMZlyhOUoLo7VCuoo6FC9Dc+c1I/e/9U1rcunsd8QUtTTSnPm8i03KdUhiHb
mKhnZ9CITDBPgVnwKatqP/xexspDiH1dT+6FyUCD7XipyKh2LQYx6IsZFIa9xjCH
OtRkmGpGcaCqlpSYbLE+sCIvSheN0wYQsf6eWWXY01BY49AIGjnpWT7hU/GHljwu
RRTuox1jmlCqWvGUsRaFDk0JGeSnLrz76RPIs2In9igwIp2SvwX6hAjz/TMq2DSv
6qRspLRRlRUndHc5IePRke7YtuMs86QcJmrnr1xoARfHn4r1vyzPXTUq1JNofLSr
3oU+9/d1c20jFQEG7eSyhCI7v4sQIx5DV3casl288+sfuv++Nye0bYmw8jHpGC8p
HbzLNCsw9bPlUViCtt/sUehU9dvblK4WNltUX7h7AKTnAgMBAAE=
-----END PUBLIC KEY-----"""


def _summary(db, cfg):
    import json, bisect, statistics
    from collections import defaultdict, Counter
    from datetime import datetime, timezone, timedelta
    from .gameday import parse_bet, find_game, board_games, GROUPS
    from .sources import espn
    from .http import Http
    from .fees import taker_fee_total
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def when(s):
        try:
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    h = Http(user_agent="kalshi-weather-check")
    res = {r["ticker"]: r["result"] for r in db.q("SELECT ticker, result FROM settlements WHERE ticker LIKE 'KXNBAGAME%' OR ticker LIKE 'KXNCAAMBGAME%' OR ticker LIKE 'KXNCAAWBGAME%'")}
    snaps = defaultdict(list)
    labels = {}
    for r in db.q("""SELECT ticker, label, fetched_at, yes_ask, yes_bid FROM market_snapshots WHERE series IN ('KXNBAGAME','KXNCAAMBGAME','KXNCAAWBGAME')
                     AND fetched_at >= '2026-11-25'"""):
        if res.get(r["ticker"]) in ("yes", "no"):
            snaps[r["ticker"]].append((r["fetched_at"], r["yes_ask"], r["yes_bid"]))
            labels[r["ticker"]] = r["label"]
    P("3 settled markets with snapshots", len(snaps))
    boards, sums = {}, {}
    calls = 0
    bets, allpts = [], []
    skip = Counter()
    order = sorted(snaps, key=lambda t: (0 if t.startswith("KXNBA") else 1, t))
    for tk in order:
        info = parse_bet(tk, labels[tk])
        if not info or info.get("kind") != "winner":
            skip["parse"] += 1; continue
        key = (info["sport"], info["date"])
        if key not in boards:
            try:
                params = {"dates": info["date"].strftime("%Y%m%d"), "limit": 400}
                if GROUPS.get(info["sport"]):
                    params["groups"] = GROUPS[info["sport"]]
                boards[key] = board_games(espn.scoreboard(h, info["sport"], **params))
            except Exception:
                boards[key] = []
        g, mine = find_game(info, boards[key])
        if not g or not mine:
            skip["no game"] += 1; continue
        gid = g["id"]
        if gid not in sums:
            if calls >= 1100:
                skip["cap"] += 1; continue
            calls += 1
            try:
                s = espn.summary(h, info["sport"], gid)
            except Exception:
                sums[gid] = None; continue
            plays = {str(p.get("id")): p for p in s.get("plays") or []}
            seq = []
            for w in s.get("winprobability") or []:
                p = plays.get(str(w.get("playId")))
                t = when(p.get("wallclock")) if p else None
                if t and isinstance(w.get("homeWinPercentage"), (int, float)):
                    seq.append((t, float(w["homeWinPercentage"]), p.get("period", {}).get("number") if isinstance(p.get("period"), dict) else p.get("period")))
            seq.sort(key=lambda x: x[0])
            sums[gid] = seq
        seq = sums.get(gid)
        if not seq:
            skip["no winprob"] += 1; continue
        times = [x[0] for x in seq]
        first_bet = None
        won = res[tk] == "yes"
        for at, ask, bid in sorted(snaps[tk]):
            t = when(at)
            if not t or t < times[0] or t > times[-1] or ask is None:
                continue
            i = bisect.bisect_right(times, t) - 1
            if i < 0:
                continue
            hp = seq[i][1]
            p = hp if mine == "home" else 1 - hp
            per = seq[i][2]
            allpts.append((p, ask, won, per))
            if first_bet is None and 0.03 <= ask <= 0.97:
                gap = p - ask - taker_fee_total(ask, 1, 0.07)
                if gap >= 0.05:
                    first_bet = (p, ask, won, per, tk.split("-")[0])
        if first_bet:
            bets.append(first_bet)
    P("3 espn summaries", calls, "skips", json.dumps(skip))
    P("3 in-game snapshot points", len(allpts), "markets bet", len(bets))
    if allpts:
        P("3 brier ESPN live %.4f vs Kalshi price %.4f (in-game snapshots)" % (statistics.mean((p - w) ** 2 for p, a, w, _ in allpts), statistics.mean((a - w) ** 2 for p, a, w, _ in allpts)))
    def agg(name, xs):
        if not xs:
            return
        n = len(xs); w = sum(x[2] for x in xs)
        pnl = sum((1 - x[1] if x[2] else -x[1]) - taker_fee_total(x[1], 1, 0.07) for x in xs)
        P("  %-40s n=%4d won=%4d espn_exp=%6.1f price_exp=%6.1f pnl=%+7.2f avg=%+5.1fc" % (name, n, w, sum(x[0] for x in xs), sum(x[1] for x in xs), pnl, 100 * pnl / n))
    agg("ESPN 5+ above Kalshi after fee, first moment", bets)
    for s in ("KXNBAGAME", "KXNCAAMBGAME", "KXNCAAWBGAME"):
        agg(s, [b for b in bets if b[4] == s])
    for lab, f in (("1st half", lambda b: (b[3] or 0) <= 2 and b[4] == "KXNBAGAME" or (b[3] or 0) <= 1 and b[4] != "KXNBAGAME"),):
        agg(lab, [b for b in bets if f(b)])
        agg("2nd half or later", [b for b in bets if not f(b)])
    agg("price under 50c", [b for b in bets if b[1] < 0.5])
    agg("price 50-85c", [b for b in bets if 0.5 <= b[1] < 0.85])
    agg("price 85c+", [b for b in bets if b[1] >= 0.85])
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
