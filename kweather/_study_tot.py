"""Temporary study (Dec 16): practice-test totals before and after the 1-share change.
App practice aggregates only; no account data."""


class _R(dict):
    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return dict.__getitem__(self, k)


class _Old:
    """The database as the old code read it: stake 1, so pnl_dollars counts at its full size."""
    def __init__(self, db):
        self.db = db

    def q(self, sql, args=()):
        out = []
        for r in self.db.q(sql, args):
            d = _R(zip(r.keys(), tuple(r)))
            if "stake" in d:
                d["stake"] = 1
            out.append(d)
        return out

    def __getattr__(self, k):
        return getattr(self.db, k)


def run(db, cfg):
    from . import new_sources, polymarket, longshot, closing, market_check
    old = _Old(db)
    def tot(x):
        if isinstance(x, dict):
            if "pnl" in x and isinstance(x["pnl"], (int, float)):
                return x["pnl"], x.get("n") or x.get("done") or 0
            s, n = 0.0, 0
            for v in x.values():
                a, b = tot(v)
                s += a; n += b
            return s, n
        return 0.0, 0
    for name, fn in (("new sources", lambda d: new_sources.stats(d, cfg)),
                     ("polymarket", lambda d: polymarket.stats(d, cfg)),
                     ("long-shot", lambda d: longshot.summary(d)),
                     ("smaller types", lambda d: closing._smaller_type_stats(d)),
                     ("is it beating kalshi", lambda d: market_check.scorecard(d))):
        try:
            a, b = fn(old), fn(db)
            if name == "is it beating kalshi":
                for k in sorted(b):
                    print(f"STUDY {name} {k}: n={b[k]['n']} old={a.get(k, {}).get('pnl', 0):+.2f} new={b[k]['pnl']:+.2f}")
                continue
            (oa, on), (na, nn) = tot(a or {}), tot(b or {})
            print(f"STUDY {name}: n={nn} old={oa:+.2f} new={na:+.2f}")
            if name in ("new sources", "polymarket") and isinstance(b, dict):
                for k, v in b.items():
                    print(f"STUDY   {name} {k}: n={tot(v)[1]} old={tot((a or {}).get(k) or {})[0]:+.2f} new={tot(v)[0]:+.2f}")
        except Exception as e:
            print(f"STUDY {name} failed: {type(e).__name__}: {e}")
