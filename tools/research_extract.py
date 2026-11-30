"""Temporary research helper (read-only): prints row counts and a compressed extract
of the tables needed to study how to find more picks. Nothing is changed."""
import base64, csv, gzip, io, sqlite3, sys

db = sqlite3.connect(sys.argv[1])
q = lambda s, a=(): db.execute(s, a).fetchall()
print("tables:", [r[0] for r in q("select name from sqlite_master where type='table'")])
for t in ["evaluations", "picks", "bet_results", "settlements", "props_lines", "raw_responses",
          "market_starts", "runs", "market_snapshots", "sports_odds", "combo_checks"]:
    try:
        print(t, q(f"select count(*) from {t}")[0][0])
    except Exception as e:
        print(t, e)
print("raw sources:", q("select source, count(*), min(fetched_at), sum(length(body)) from raw_responses group by source"))

def cols(t):
    return [r[1] for r in q(f"pragma table_info({t})")]

PARTS = {
    "ev": ("""select run_id, evaluated_at, category, city, ticker, market_date, side, round(prob,4), price,
              round(ev_cents,2), contracts_available, flagged, substr(coalesce(skip_reason,''),1,40), model_version
              from evaluations where category in ('props','sports')""", None),
    "picks": ("select * from picks", None),
    "bets": ("select * from bet_results", None),
    "settle": ("select ticker, result, settled_value, recorded_at from settlements", None),
    "starts": ("select * from market_starts", None),
    "lines": ("select * from props_lines", None),
    "odds": ("select * from sports_odds", None),
    "meta": ("select * from sports_meta", None),
    "runs": ("select id, started_at, kind from runs", None),
    "combos": ("select * from combo_checks", None),
    "clegs": ("select * from combo_legs", None),
    "snapsports": ("""select run_id, fetched_at, series, ticker, event_ticker, market_date, label, yes_bid, yes_ask, no_bid, no_ask, volume, status
                     from market_snapshots where category!='weather'""", None),
    "series": ("select * from series_info", None),
}
only = sys.argv[2].split(",") if len(sys.argv) > 2 else list(PARTS)
for name in only:
    sql = PARTS[name][0]
    cur = db.execute(sql)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([d[0] for d in cur.description])
    n = 0
    for r in cur:
        w.writerow(r); n += 1
    blob = base64.b64encode(gzip.compress(buf.getvalue().encode(), 9)).decode()
    print(f"@@BEGIN {name} rows={n} b64={len(blob)}")
    for i in range(0, len(blob), 4000):
        print("@@" + blob[i:i + 4000])
    print(f"@@END {name}")
