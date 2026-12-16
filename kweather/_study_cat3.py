"""TEMPORARY: is tonight's NC State game in Game day's new-bet list? Public market data only."""
from . import gameday


def run_study(db, cfg, out):
    d = gameday.load(db) or {}
    cat = d.get("cat") or {}
    e = cat.get("e") or {}
    hits = {k: v for k, v in e.items() if "NCST" in k or "UNC" in k}
    out(f"== Cat3 built {d.get('built_at')}: events {len(e)}; NC State/UNC keys: {hits}")
    rows = db.q("SELECT DISTINCT ticker FROM market_snapshots WHERE run_id=(SELECT MAX(run_id) FROM market_snapshots) AND ticker LIKE '%NCSTUNC%'")
    out(f"== Cat3 snapshots NCSTUNC: {[r['ticker'] for r in rows]}")
