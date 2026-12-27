import sys, os
sys.path.insert(0, os.getcwd())
from kweather.storage import DB
db = DB("data/weather.db")
r = db.q("SELECT id, started_at FROM runs WHERE started_at>='2026-12-25T14:00' ORDER BY id LIMIT 1")[0]; print(tuple(r))
for k in ("Bennett Stirtz%1+ threes","RJ Harvey%15+ receiving yards","Paul George%2+ threes","Jordan Love%200+ passing","Colby Parkinson%15+ receiving"):
    for e in db.q("SELECT e.ticker, e.label, e.side, e.price, e.contracts_available, e.prob, s.start, t.result FROM evaluations e LEFT JOIN market_starts s ON s.ticker=e.ticker LEFT JOIN settlements t ON t.ticker=e.ticker WHERE run_id=? AND label LIKE ? ORDER BY e.ticker", (r["id"], k+"%")): print(tuple(e))
print([tuple(x) for x in db.q("SELECT COUNT(*), AVG(yes_ask/legs_prob) FROM combo_checks WHERE legs>=5 AND same_game=0 AND substr(checked_at,1,10)='2026-12-25' AND legs_prob>.1 AND yes_ask<.99")])
