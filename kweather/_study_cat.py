"""TEMPORARY (Dec 15): Game day live-add catalog check. Public market data only."""
import json
from datetime import datetime, timezone
from . import gameday


def run_study(db, cfg, out):
    out("== Catalog check ==")
    row = db.q("SELECT * FROM gameday")
    d = json.loads(row[0][1]) if row else {}
    cat = d.get("cat") or {}
    e = cat.get("e") or {}
    out(f"cat events {len(e)}, players {len(cat.get('p') or {})}, extra games {len(cat.get('g') or {})}")
    by = {}
    for k in e:
        by.setdefault(k.split("-")[0], []).append(k)
    for s, ks in sorted(by.items()):
        out(f"  {s}: {len(ks)} e.g. {ks[:4]}")
    want = "KXNCAAWBGAME-26DEC15FAUUCF"
    out(f"{want} in catalog: {want in e} -> {e.get(want)}")
    rid = db.q("SELECT MAX(run_id) r FROM market_snapshots")[0]["r"]
    snaps = db.q("SELECT ticker, label, series FROM market_snapshots WHERE run_id=? AND ticker LIKE ?", (rid, want + "%"))
    out(f"snapshots run {rid} for {want}: {[(s['ticker'], s['label'], s['series']) for s in snaps]}")
    n = db.q("""SELECT series, COUNT(*) n FROM market_snapshots WHERE run_id=? AND series LIKE 'KXNCAA%' GROUP BY 1""", (rid,))
    out(f"college snapshot counts: {[(r['series'], r['n']) for r in n]}")
    for s in snaps:
        out(f"  parse_bet: {gameday.parse_bet(s['ticker'], s['label'])}")
    out(f"GAME_SERIES has KXNCAAWBGAME: {'KXNCAAWBGAME' in gameday.GAME_SERIES}")
    today = datetime.now(timezone.utc).astimezone(gameday.EASTERN).date()
    rows = gameday._catalog_markets(db, today)
    wb = [t for t, i in rows if t.startswith("KXNCAAWBGAME")]
    out(f"catalog rows {len(rows)}, women's college {len(wb)}: {wb[:10]}")
