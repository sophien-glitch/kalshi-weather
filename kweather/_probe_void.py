"""Temporary: counts practice picks graded void and still open (app picks only)."""
import json


def run(db, cfg):
    from .learning import kind_name
    for r in db.q("""SELECT ticker, side, market_date, price, pnl_dollars, settled_value, stake FROM picks
                     WHERE result='void' ORDER BY market_date"""):
        d = dict(r)
        try:
            d["kind"] = kind_name(r)
        except Exception as e:
            d["kind"] = f"? {e}"
        print("VOID " + json.dumps(d))
    for r in db.q("""SELECT market_date, category, COUNT(*) n FROM picks WHERE result IS NULL
                     GROUP BY 1, 2 ORDER BY 1"""):
        print("OPEN " + json.dumps(dict(r)))
    for t in ("cut_practice", "safer_practice", "pinnacle_practice"):
        print("TBL", t, json.dumps([dict(x) for x in db.q(f"SELECT result, COUNT(*) n FROM {t} GROUP BY 1")]))
    print("VS", db.q("SELECT COUNT(*) n FROM void_settlements")[0]["n"])
