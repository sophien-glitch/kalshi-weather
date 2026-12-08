"""Temporary probe: practice total split by kind (practice picks only, no account data)."""


def run(db):
    def show(title, rows):
        print(f"\n== {title}")
        for r in rows:
            print("  " + " | ".join(f"{k}={r[k]}" for k in r.keys()))
    show("all", db.q("""SELECT COUNT(*) n, SUM(result='won') w, ROUND(SUM(pnl_dollars),2) pnl,
                        ROUND(SUM(price*stake),2) staked FROM picks WHERE result IS NOT NULL"""))
    show("stake", db.q("SELECT stake, COUNT(*) n FROM picks WHERE result IS NOT NULL GROUP BY stake"))
    show("by category", db.q("""SELECT category, COUNT(*) n, SUM(result='won') w, ROUND(SUM(pnl_dollars),2) pnl,
                        ROUND(SUM(price*stake),2) staked FROM picks WHERE result IS NOT NULL GROUP BY category"""))
    show("by category+side", db.q("""SELECT category, side, COUNT(*) n, SUM(result='won') w,
                        ROUND(SUM(pnl_dollars),2) pnl FROM picks WHERE result IS NOT NULL GROUP BY category, side"""))
    show("by category+tier", db.q("""SELECT category, side, tier, COUNT(*) n, SUM(result='won') w,
                        ROUND(SUM(pnl_dollars),2) pnl FROM picks WHERE result IS NOT NULL
                        GROUP BY category, side, tier ORDER BY category, side, tier"""))
    show("non-weather by week", db.q("""SELECT strftime('%Y-%W', market_date) wk, COUNT(*) n,
                        ROUND(SUM(pnl_dollars),2) pnl FROM picks WHERE result IS NOT NULL AND category!='weather'
                        GROUP BY wk ORDER BY wk"""))
    show("props series", db.q("""SELECT substr(ticker,1,instr(ticker,'-')-1) series, side, COUNT(*) n,
                        SUM(result='won') w, ROUND(SUM(pnl_dollars),2) pnl FROM picks
                        WHERE result IS NOT NULL AND category='props' GROUP BY series, side ORDER BY pnl""" ))
