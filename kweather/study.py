"""Temporary study: dump settled practice picks (the app's own data) for a backtest."""


def run_study(db, cfg, _):
    cols = [r["name"] for r in db.q("PRAGMA table_info(picks)")]
    want = [c for c in ("category", "ticker", "side", "price", "fee", "prob", "ev_cents", "tier", "mode",
                        "created_at", "settled_at", "result", "market_date") if c in cols]
    print("SCOLS " + ",".join(want))
    for r in db.q(f"SELECT {', '.join(want)} FROM picks WHERE result IN ('won','lost') AND created_at >= '2026-11-15' ORDER BY created_at"):
        print("SROW " + "|".join("" if r[c] is None else str(r[c]) for c in want))
