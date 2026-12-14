"""Next morning: reads Kalshi's own result for every range the app priced,
then grades the practice bets. Kalshi's result follows the official NWS
climate report, so this is the same answer you'd get paid on."""
from datetime import timedelta

from .fees import taker_fee_total
from .sources.kalshi import parse_market


def pick_pnl(side, price, stake, result, rate=0.07):
    fee = taker_fee_total(price, stake, rate)
    won = (result == side)
    return won, (stake * (1 - price) - fee) if won else (-stake * price - fee)


def settle_pending(db, kalshi, now_utc, cfg):
    # Any day that has ended in every US time zone. Ranges Kalshi hasn't
    # settled yet are simply checked again on the next run.
    cutoff = (now_utc - timedelta(hours=8)).date().isoformat()
    events = [r["event_ticker"] for r in db.q(
        """SELECT DISTINCT e.event_ticker FROM evaluations e
           LEFT JOIN settlements s ON s.ticker = e.ticker
           WHERE s.ticker IS NULL AND e.market_date < ?
             AND (e.category IN ('weather', 'sports', 'props')
                  OR e.ticker IN (SELECT ticker FROM picks WHERE result IS NULL))""", (cutoff,))]
    recorded = 0
    for ev in events:
        for raw in kalshi.event_markets(ev):
            m = parse_market(raw)
            if m["result"] in ("yes", "no"):
                db.x("INSERT OR REPLACE INTO settlements VALUES (?,?,?,?,?)",
                     (m["ticker"], m["event_ticker"], m["result"], m["expiration_value"],
                      now_utc.isoformat(timespec="seconds")))
                recorded += 1
    rate = float(cfg["picks"].get("fee_rate", 0.07))
    graded = 0
    for p in db.q("""SELECT p.id, p.side, p.price, p.stake, s.result, s.settled_value
                     FROM picks p JOIN settlements s ON s.ticker = p.ticker
                     WHERE p.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], p["stake"], p["result"], rate)
        db.x("UPDATE picks SET result=?, settled_value=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", p["settled_value"], now_utc.isoformat(timespec="seconds"),
              round(pnl, 2), p["id"]))
        graded += 1
    # Practice-only cut picks (props.record_cut_practice): one share each, after the fee.
    from .props import CUT_SCHEMA
    db.x(CUT_SCHEMA)
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM cut_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE cut_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    # Practice-only safer lines (props.record_safer_lines): one share each, after the fee.
    from .props import SAFER_SCHEMA
    db.x(SAFER_SCHEMA)
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM safer_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE safer_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    # Practice-only Pinnacle game bets (pinnacle.py): one share each, after the fee.
    from .pinnacle import PRACTICE_SCHEMA
    db.x(PRACTICE_SCHEMA)
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM pinnacle_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE pinnacle_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    # Practice-only "five sure things" combo (sure5.py): its own try, so a problem there
    # never stops the rest of the grading.
    try:
        from .sure5 import settle_sure5
        graded += settle_sure5(db, now_utc.isoformat(timespec="seconds"), rate,
                               int(cfg["picks"].get("paper_stake", 10)))
    except Exception:
        pass
    # Combos the app built and showed (combo_log.py), Dec 14: its own try too.
    try:
        from .combo_log import settle as settle_built
        graded += settle_built(db, now_utc.isoformat(timespec="seconds"))
    except Exception:
        pass
    db.commit()
    return {"ranges_recorded": recorded, "picks_graded": graded}
