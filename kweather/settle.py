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


# Dec 17: Kalshi settles a player prop at a set price, not Yes or No, when the player
# doesn't play or the game is cancelled (its result says "scalar"). Those picks are graded
# "void": kept with what Kalshi paid, but left out of every won/lost count, like a refund.
VOID_SCHEMA = """CREATE TABLE IF NOT EXISTS void_settlements (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, yes_value REAL, reason TEXT, recorded_at TEXT)"""
PRACTICE_TABLES = ("picks", "cut_practice", "safer_practice", "pinnacle_practice", "ingame_fav", "started_keep", "ingame_half", "college_form_practice")
DIRECT_MAX = 60   # markets looked up one by one per run


def void_pnl(side, price, stake, yes_value, rate=0.07):
    """Money on a pick Kalshi settled at a set price: Yes is paid yes_value, No the rest."""
    pays = yes_value if side == "yes" else 1 - yes_value
    return stake * (pays - price) - taker_fee_total(price, stake, rate)


def _yes_value(raw):
    v = raw.get("settlement_value_dollars")
    if v in (None, ""):
        v = raw.get("settlement_value")
        v = None if v in (None, "") else float(v) / 100
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 0 <= v <= 1 else None


def _record(db, raw, now_iso):
    """Saves one market's result. Returns 1 if it was settled (Yes, No or a set price)."""
    m = parse_market(raw)
    if not m["ticker"]:
        return 0
    if m["result"] in ("yes", "no"):
        db.x("INSERT OR REPLACE INTO settlements VALUES (?,?,?,?,?)",
             (m["ticker"], m["event_ticker"], m["result"], m["expiration_value"], now_iso))
        return 1
    if m["result"] == "scalar" and (m["status"] or "") in ("finalized", "settled"):
        v = _yes_value(raw)
        if v is not None:
            db.x("INSERT OR REPLACE INTO void_settlements VALUES (?,?,?,?,?)",
                 (m["ticker"], m["event_ticker"], v, m["expiration_value"], now_iso))
            return 1
    return 0


def settle_pending(db, kalshi, now_utc, cfg):
    # Any day that has ended in every US time zone. Ranges Kalshi hasn't
    # settled yet are simply checked again on the next run.
    cutoff = (now_utc - timedelta(hours=8)).date().isoformat()
    db.x(VOID_SCHEMA)
    now_iso = now_utc.isoformat(timespec="seconds")
    events = [r["event_ticker"] for r in db.q(
        """SELECT DISTINCT e.event_ticker FROM evaluations e
           LEFT JOIN settlements s ON s.ticker = e.ticker
           LEFT JOIN void_settlements v ON v.ticker = e.ticker
           WHERE s.ticker IS NULL AND v.ticker IS NULL AND e.market_date < ?
             AND (e.category IN ('weather', 'sports', 'props')
                  OR e.ticker IN (SELECT ticker FROM picks WHERE result IS NULL))""", (cutoff,))]
    recorded = 0
    for ev in events:
        for raw in kalshi.event_markets(ev):
            recorded += _record(db, raw, now_iso)
    # Kalshi's event list leaves out older settled markets, so picks still open after their
    # day are looked up one market at a time (Dec 17: 63 practice picks sat open for weeks).
    from .props import CUT_SCHEMA, SAFER_SCHEMA
    from .pinnacle import PRACTICE_SCHEMA
    from .ingame_fav import SCHEMA as FAV_SCHEMA
    from .started_keep import SCHEMA as KEEP_SCHEMA
    from .ingame_half import SCHEMA as HALF_SCHEMA
    from .college_form import PRACTICE_SCHEMA as FORM_SCHEMA
    for schema in (CUT_SCHEMA, SAFER_SCHEMA, PRACTICE_SCHEMA, FAV_SCHEMA, KEEP_SCHEMA, HALF_SCHEMA, FORM_SCHEMA):
        db.x(schema)
    stuck = db.q(" UNION ".join(
        f"""SELECT DISTINCT t.ticker, t.market_date FROM {tbl} t
            LEFT JOIN settlements s ON s.ticker = t.ticker
            LEFT JOIN void_settlements v ON v.ticker = t.ticker
            WHERE t.result IS NULL AND t.ticker IS NOT NULL AND t.market_date < ?
              AND s.ticker IS NULL AND v.ticker IS NULL""" for tbl in PRACTICE_TABLES)
        + " ORDER BY 2, 1", (cutoff,) * len(PRACTICE_TABLES))
    for r in stuck[:DIRECT_MAX]:
        try:
            raw = kalshi.market(r["ticker"])
        except Exception:
            continue
        if raw:
            recorded += _record(db, raw, now_iso)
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
    graded += _grade_void(db, "picks", rate, now_iso)
    # Practice-only cut picks (props.record_cut_practice): one share each, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM cut_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE cut_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "cut_practice", rate, now_iso)
    # Practice-only safer lines (props.record_safer_lines): one share each, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM safer_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE safer_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "safer_practice", rate, now_iso)
    # Practice-only Pinnacle game bets (pinnacle.py): one share each, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM pinnacle_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE pinnacle_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "pinnacle_practice", rate, now_iso)
    # Practice-only basketball favorites during the game (ingame_fav.py), Dec 17: 1 share, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM ingame_fav c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE ingame_fav SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "ingame_fav", rate, now_iso)
    # Bet now picks kept after their game starts (started_keep.py), Dec 18: 1 share, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM started_keep c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE started_keep SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "started_keep", rate, now_iso)
    # Basketball second halves when ESPN's chance beats the price (ingame_half.py), Dec 19: 1 share, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM ingame_half c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE ingame_half SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "ingame_half", rate, now_iso)
    # College teams in better recent form (college_form.py), Dec 19: 1 share, after the fee.
    for p in db.q("""SELECT c.id, c.side, c.price, s.result FROM college_form_practice c
                     JOIN settlements s ON s.ticker = c.ticker WHERE c.result IS NULL"""):
        won, pnl = pick_pnl(p["side"], p["price"], 1, p["result"], rate)
        db.x("UPDATE college_form_practice SET result=?, settled_at=?, pnl_dollars=? WHERE id=?",
             ("won" if won else "lost", now_utc.isoformat(timespec="seconds"), round(pnl, 4), p["id"]))
        graded += 1
    graded += _grade_void(db, "college_form_practice", rate, now_iso)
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


def _grade_void(db, table, rate, now_iso):
    """Grades a table's open picks that Kalshi settled at a set price as "void"."""
    stake = "p.stake" if table == "picks" else "1"
    n = 0
    for p in db.q(f"""SELECT p.id, p.side, p.price, {stake} AS stake, v.yes_value, v.reason
                      FROM {table} p JOIN void_settlements v ON v.ticker = p.ticker
                      WHERE p.result IS NULL"""):
        pnl = void_pnl(p["side"], p["price"], p["stake"], p["yes_value"], rate)
        if table == "picks":
            db.x("UPDATE picks SET result='void', settled_value=?, settled_at=?, pnl_dollars=? WHERE id=?",
                 (p["reason"], now_iso, round(pnl, 2), p["id"]))
        else:
            db.x(f"UPDATE {table} SET result='void', settled_at=?, pnl_dollars=? WHERE id=?",
                 (now_iso, round(pnl, 4), p["id"]))
        n += 1
    return n
