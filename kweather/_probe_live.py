"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEApUEQuvNpE/vo3nY5ub1K
AgXr8cmfCWsRa1/DnVz2ww3YrxsS71NTdcp0UVtjoMqhqOGouJPJTF3YIssxk0jH
9hsmgFkmFCsLgo2fWi678X86TD+tQv0vMdo++KVmdICIG8M8tQQSGdDwT8OaS2CA
YDIByq32ZAFcUFr95MQ9uliEJXpbm8QGblE1uT6PZI8XlAlOq3KnlUYqowqGHZFU
ybBn4aS8sf8QE0skkuG0GjbIvXX32mDh1ZPOPvevcnG+dNFxbVJ+xMwIG6Lobx+s
oR8JFvDLpn5E+0xeO0AEiCKYDd1+SI/i3ilKAQlCrhtAoapHnKdsrF1N2RPQAtwq
9B6H/hXFdxqChHrRZq0RW8UK1dJ+4HZLMZDQJhYQzPCLdX79IeIgn0pyjvLSi1w3
yPlQEgGjqbRr4e/Sz5780kr9/cgggEoy/8kUUb0zYnOm0mmF9mbMK/s4hc4Hi+6d
6wxF7DMNjFgv5uxiVFcK3Bt/oP3pLBSHNiTQ2MJ680C3AgMBAAE=
-----END PUBLIC KEY-----
"""

def _summary(db, cfg):
    import math, traceback
    from collections import defaultdict
    from datetime import datetime, timezone
    from . import closing
    from .digest import is_hidden, order_plan, thin_market
    from .betnow import gain_cents, bar_cents, is_small
    from .fees import taker_fee_total
    out = []
    P = lambda *a: out.append(" ".join(str(x) for x in a))
    try:
        closing.use_db(db)
    except Exception:
        P("use_db failed")
    try:
        def ts(s):
            if not s: return None
            t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        starts = {r["ticker"]: ts(r["start"]) for r in db.q("SELECT ticker, start FROM market_starts")}
        picks = {(r["ticker"], r["side"]): r for r in db.q("SELECT * FROM picks")}
        runs = {r["id"]: ts(r["started_at"]) for r in db.q("SELECT id, started_at FROM runs WHERE started_at >= '2026-12-09'")}
        rows = db.q("SELECT * FROM evaluations WHERE flagged=2 AND run_id >= ? ORDER BY run_id, prob DESC, ev_cents DESC",
                    (min(runs) if runs else 0,))
        P("ROWS", len(rows), "RUNS", len(runs))
        okcache = {}
        def ok_kind(e, pk):
            k = (e["ticker"], e["side"])
            if k not in okcache:
                d = dict(e)
                for f in ("tier", "rule_set", "created_at"):
                    if pk is not None and f in pk.keys(): d[f] = pk[f]
                v = True
                try:
                    if is_small(d) or is_hidden(d, cfg): v = False
                    elif closing.practice_only(d, cfg, d.get("created_at")): v = False
                except Exception as ex:
                    v = None
                okcache[k] = v
            return okcache[k]
        byrun = defaultdict(list); errs = 0
        for e in rows:
            rt = runs.get(e["run_id"])
            if rt is None: continue
            st = starts.get(e["ticker"])
            if st is not None and st <= rt: continue
            pk = picks.get((e["ticker"], e["side"]))
            v = ok_kind(e, pk)
            if v is None: errs += 1; continue
            if not v: continue
            if e["prob"] is None or e["price"] is None: continue
            if gain_cents(e["prob"], e["price"], cfg) < bar_cents(cfg) - 1e-9: continue
            byrun[e["run_id"]].append(e)
        P("KIND_ERRS", errs)
        # first run (and price) at which each pick reached rank <= L
        LIM = {"8": 8, "12": 12, "20": 20, "none": 10 ** 9}
        first = {L: {} for L in LIM}; best = {}
        for rid in sorted(byrun):
            for i, e in enumerate(byrun[rid]):
                k = (e["ticker"], e["side"]); rank = i + 1
                best[k] = min(best.get(k, 10 ** 9), rank)
                for L, n in LIM.items():
                    if rank <= n and k not in first[L]:
                        first[L][k] = (e, runs[e["run_id"]])
        def outcome(k, e):
            pk = picks.get(k)
            if pk is None or pk["result"] not in ("won", "lost"): return None
            n1 = 1
            try:
                ns = order_plan(e, cfg, "likely", False, bool(thin_market(e, cfg)))[0]
            except Exception:
                ns = 1
            res = []
            for n in (n1, ns):
                fee = taker_fee_total(e["price"], n)
                cost = n * e["price"] + fee
                pnl = (n - cost) if pk["result"] == "won" else -cost
                be = cost / n
                res.append((n, cost, pnl, be))
            return pk["result"], str(pk["market_date"])[:10], res
        def agg(items, label, sh):
            # items: list of (k, e, when)
            recs = []
            for k, e, when in items:
                o = outcome(k, e)
                if o: recs.append((o, e))
            n = len(recs)
            if not n:
                P(label, "n=0"); return
            won = sum(o[0] == "won" for o, e in recs)
            exp_app = sum(min(e["prob"], 0.97) for o, e in recs)
            be = sum(o[2][sh][3] for o, e in recs)
            pnl = sum(o[2][sh][2] for o, e in recs)
            spent = sum(o[2][sh][1] for o, e in recs)
            shares = sum(o[2][sh][0] for o, e in recs)
            sd = math.sqrt(sum((o[2][sh][0] ** 2) * o[2][sh][3] * (1 - o[2][sh][3]) for o, e in recs))
            days = defaultdict(float); dn = defaultdict(int)
            for o, e in recs: days[o[1]] += o[2][sh][2]; dn[o[1]] += 1
            nd = len(days); worst = min(days.items(), key=lambda x: x[1])
            P(label, "sh=%s n=%d won=%d app_exp=%.1f breakeven_wins=%.1f pnl=%+.2f spent=%.2f shares=%d c_per_share=%+.2f z=%+.2f days=%d bets_day=%.1f spent_day=%.2f worst=%s %+.2f (%d bets) first=%s last=%s"
              % (sh, n, won, exp_app, be, pnl, spent, shares, pnl / shares * 100, (pnl / sd if sd else 0), nd, n / nd, spent / nd,
                 worst[0], worst[1], dn[worst[0]], min(days), max(days)))
        windows = {
            "SINCE_DEC28": lambda k, e, when: (picks.get(k) is not None and "rule_set" in picks[k].keys() and picks[k]["rule_set"]),
            "REPLAY_3W": lambda k, e, when: "2026-12-10" <= str(e["market_date"])[:10] <= "2026-12-30",
        }
        for W, keep in windows.items():
            for sh in (0, 1):
                # groups by best rank, priced at first run within the group's top bound
                g8 = [(k,) + first["8"][k] for k in first["8"] if keep(k, *first["8"][k])]
                g920 = [(k,) + first["20"][k] for k in first["20"] if k not in first["8"] and keep(k, *first["20"][k])]
                g21 = [(k,) + first["none"][k] for k in first["none"] if k not in first["20"] and keep(k, *first["none"][k])]
                g912 = [(k,) + first["12"][k] for k in first["12"] if k not in first["8"] and keep(k, *first["12"][k])]
                agg(g8, W + " GROUP top8", sh); agg(g920, W + " GROUP 9to20", sh); agg(g21, W + " GROUP 21plus", sh)
                agg(g912, W + " GROUP 9to12", sh)
                for L in LIM:
                    agg([(k,) + first[L][k] for k in first[L] if keep(k, *first[L][k])], W + " LIMIT " + L, sh)
        # how many runs had more than 8 eligible
        over = sum(1 for r in byrun if len(byrun[r]) > 8)
        P("RUNS_WITH_ELIGIBLE", len(byrun), "OVER8", over, "MAXELIG", max((len(v) for v in byrun.values()), default=0))
        # open picks count
        P("OPEN_NOTSETTLED", sum(1 for k in first["none"] if picks.get(k) is None or picks[k]["result"] not in ("won", "lost")))
    except Exception:
        P("ERR", traceback.format_exc()[-1500:])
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
