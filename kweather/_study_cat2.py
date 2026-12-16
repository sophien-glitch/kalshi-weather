"""TEMPORARY: count Game day's new-bet list on live data. Public market data only."""
from . import gameday


def run_study(db, cfg, out):
    d = gameday.load(db) or {}
    cat = d.get("cat") or {}
    p = cat.get("p") or {}
    out(f"== Catalog live: built {d.get('built_at')}, games {len(cat.get('e') or {})}, players {len(p)}")
    for k in list(p)[:8]:
        out(f"   {k}: {p[k][:2]}")
