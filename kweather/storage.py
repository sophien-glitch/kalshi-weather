"""Everything the app sees is saved here (SQLite, one file), with timestamps,
so a better model can be tested on past days later.

Picks use a general shape (market, side, probability, price, model version,
result) that works for any Kalshi market, not just weather."""
import json
import os
import sqlite3
import zlib

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, started_at TEXT, kind TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS raw_responses (
  id INTEGER PRIMARY KEY, run_id INTEGER, fetched_at TEXT, source TEXT, key TEXT, body BLOB
);
CREATE TABLE IF NOT EXISTS market_snapshots (
  run_id INTEGER, fetched_at TEXT, category TEXT, city TEXT, series TEXT,
  ticker TEXT, event_ticker TEXT, market_date TEXT, label TEXT,
  strike_type TEXT, floor REAL, cap REAL,
  yes_bid REAL, yes_ask REAL, no_bid REAL, no_ask REAL,
  yes_ask_size REAL, no_ask_size REAL, volume REAL, status TEXT
);
CREATE TABLE IF NOT EXISTS forecast_members (
  run_id INTEGER, fetched_at TEXT, city TEXT, station TEXT, market_date TEXT,
  ensemble TEXT, model_name TEXT, member TEXT, high_f REAL
);
CREATE TABLE IF NOT EXISTS official_forecasts (
  run_id INTEGER, fetched_at TEXT, city TEXT, market_date TEXT, high_f REAL
);
CREATE TABLE IF NOT EXISTS observations (
  run_id INTEGER, fetched_at TEXT, city TEXT, station TEXT, obs_time TEXT, temp_f REAL,
  UNIQUE (station, obs_time)
);
CREATE TABLE IF NOT EXISTS point_forecasts (
    run_id INTEGER, fetched_at TEXT, city TEXT, market_date TEXT, source TEXT, model TEXT,
    high_f REAL, rest_max_f REAL);
CREATE TABLE IF NOT EXISTS weather_blend (
    run_id INTEGER, evaluated_at TEXT, city TEXT, ticker TEXT, market_date TEXT,
    app_yes REAL, market_yes REAL, used_yes REAL, anchor_f REAL, model_version TEXT);
CREATE TABLE IF NOT EXISTS evaluations (
  run_id INTEGER, evaluated_at TEXT, category TEXT, city TEXT, ticker TEXT,
  event_ticker TEXT, market_date TEXT, label TEXT, side TEXT,
  prob REAL, price REAL, fee REAL, ev_cents REAL, contracts_available REAL,
  flagged INTEGER, skip_reason TEXT, model_version TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS picks (
  id INTEGER PRIMARY KEY, created_at TEXT, last_flagged_at TEXT, run_id INTEGER,
  category TEXT, city TEXT, ticker TEXT, event_ticker TEXT, market_date TEXT,
  label TEXT, side TEXT, prob REAL, price REAL, fee REAL, ev_cents REAL,
  contracts_available REAL, stake INTEGER, model_version TEXT, reason TEXT,
  mode TEXT DEFAULT 'practice',
  result TEXT, settled_value TEXT, settled_at TEXT, pnl_dollars REAL,
  UNIQUE (ticker, side)
);
-- Dec 28 (4-part plan, her yes): the one execution test, buy now vs post 2c lower. One row per
-- tagged pick, written once when it first shows on Bet now; the result columns are filled once,
-- after the game, and never changed again (exec_test.py).
CREATE TABLE IF NOT EXISTS exec_test (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_set     TEXT NOT NULL,
  enrolled_at  TEXT NOT NULL,
  ticker       TEXT NOT NULL,
  side         TEXT NOT NULL,
  category     TEXT NOT NULL,
  kind         TEXT,
  prob         REAL NOT NULL,
  read_at      TEXT,
  ask          REAL NOT NULL,
  ask_fee      REAL NOT NULL,
  post_price   REAL NOT NULL,
  post_fee     REAL NOT NULL,
  fee_type     TEXT,
  start_at     TEXT,
  graded_at    TEXT,
  trades_seen  INTEGER,
  way2_touched INTEGER,
  way2_through INTEGER,
  result       TEXT,
  way1_pnl     REAL,
  way2_pnl     REAL,
  UNIQUE (rule_set, ticker, side)
);
CREATE TABLE IF NOT EXISTS bet_markets (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, label TEXT, strike_type TEXT, floor REAL, cap REAL,
  status TEXT, result TEXT, expiration_value TEXT, fetched_at TEXT, market_date TEXT
);
CREATE TABLE IF NOT EXISTS bet_results (
  key TEXT PRIMARY KEY, source TEXT, line INTEGER, day TEXT, city TEXT, label TEXT, ticker TEXT,
  side TEXT, price REAL, contracts INTEGER, fees REAL, sold_price REAL, status TEXT, pnl REAL,
  settled_value TEXT, followed_pick INTEGER, note TEXT, problem TEXT, graded_at TEXT
);
CREATE TABLE IF NOT EXISTS bet_problems (id INTEGER PRIMARY KEY, problem TEXT);
CREATE TABLE IF NOT EXISTS bet_meta (source TEXT, updated_at TEXT);
-- Dec 26 (her yes): each of your bets once it has settled, so it keeps its result when
-- Kalshi's account lists stop including older payouts.
CREATE TABLE IF NOT EXISTS bet_kept (ticker TEXT PRIMARY KEY, row_json TEXT, kept_at TEXT);
CREATE TABLE IF NOT EXISTS unfilled_orders (
  order_id TEXT, ticker TEXT, title TEXT, side TEXT, price REAL, unfilled REAL, created TEXT, ended TEXT,
  read_at TEXT
);
CREATE TABLE IF NOT EXISTS waiting_orders (
  ticker TEXT, title TEXT, side TEXT, action TEXT, price REAL, remaining REAL, created TEXT,
  bid_now REAL, ask_now REAL, read_at TEXT
);
CREATE TABLE IF NOT EXISTS decided_today (
  run_id INTEGER, ticker TEXT, market_date TEXT, yes_result TEXT, obs_max_f REAL
);
CREATE TABLE IF NOT EXISTS pick_marks (
  ticker TEXT PRIMARY KEY, fetched_at TEXT, yes_bid REAL, yes_ask REAL, no_bid REAL, no_ask REAL,
  status TEXT, result TEXT, settles_at TEXT
);
CREATE TABLE IF NOT EXISTS tennis_watch (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, player TEXT, pre_price REAL, seen_at TEXT
);
CREATE TABLE IF NOT EXISTS tennis_trials (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, player TEXT, opponent TEXT, pre_price REAL,
  price REAL, first_set TEXT, logged_at TEXT, stake INTEGER, result TEXT, pnl_dollars REAL,
  settled_at TEXT
);
CREATE TABLE IF NOT EXISTS series_info (
  series TEXT PRIMARY KEY, category TEXT, title TEXT
);
CREATE TABLE IF NOT EXISTS sports_odds (
  fetched_at TEXT, league TEXT, event_id TEXT, commence_time TEXT, home TEXT, away TEXT,
  home_prob REAL, away_prob REAL, books INTEGER
);
CREATE TABLE IF NOT EXISTS sports_meta (
  league TEXT PRIMARY KEY, fetched_at TEXT, credits_left TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS props_lines (
  fetched_at TEXT, league TEXT, player TEXT, stat TEXT, line REAL, p_over REAL, books INTEGER,
  start TEXT
);
CREATE TABLE IF NOT EXISTS player_games (
  league TEXT, game_id TEXT, game_date TEXT, player_id TEXT, player TEXT, norm TEXT, team TEXT,
  team_name TEXT, position TEXT, minutes REAL, played INTEGER, stats TEXT,
  UNIQUE (league, game_id, player_id)
);
CREATE INDEX IF NOT EXISTS player_games_norm ON player_games (league, norm, game_date);
CREATE TABLE IF NOT EXISTS stats_fetched (
  league TEXT, key TEXT, fetched_at TEXT, done INTEGER, PRIMARY KEY (league, key)
);
CREATE TABLE IF NOT EXISTS upcoming_games (
  league TEXT, game_id TEXT, start TEXT, home TEXT, away TEXT, fetched_at TEXT,
  PRIMARY KEY (league, game_id)
);
CREATE TABLE IF NOT EXISTS game_lines (
  league TEXT, game_id TEXT, start TEXT, home TEXT, away TEXT, home_spread REAL, total REAL,
  neutral INTEGER, indoor INTEGER, fetched_at TEXT, PRIMARY KEY (league, game_id)
);
CREATE TABLE IF NOT EXISTS game_weather (
  league TEXT, game_id TEXT, fetched_at TEXT, wind_mph REAL, precip_in REAL, snow_in REAL, temp_f REAL,
  PRIMARY KEY (league, game_id)
);
CREATE TABLE IF NOT EXISTS injury_seen (
  league TEXT, norm TEXT, first_seen TEXT, PRIMARY KEY (league, norm)
);
CREATE TABLE IF NOT EXISTS market_starts (
  ticker TEXT PRIMARY KEY, start TEXT
);
CREATE TABLE IF NOT EXISTS injury_reports (
  fetched_at TEXT, league TEXT, source TEXT, posted TEXT, norm TEXT, player TEXT, team_name TEXT,
  status TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS combo_leg_prices (
  ticker TEXT, leg_ticker TEXT, side TEXT, leg_bid REAL, leg_ask REAL, checked_at TEXT,
  PRIMARY KEY (ticker, leg_ticker)
);
CREATE TABLE IF NOT EXISTS combo_checks (
  run_id INTEGER, checked_at TEXT, ticker TEXT, mine INTEGER, legs INTEGER, legs_priced INTEGER,
  same_game INTEGER, legs_prob REAL, yes_ask REAL, yes_bid REAL, label TEXT
);
CREATE TABLE IF NOT EXISTS settlements (
  ticker TEXT PRIMARY KEY, event_ticker TEXT, result TEXT, settled_value TEXT, recorded_at TEXT
);
-- Lookups by market and by run. Without these, the practice scorecard read every saved
-- price once per pick, and by Dec 12 the page took over 37 minutes to build.
CREATE INDEX IF NOT EXISTS evaluations_ticker ON evaluations (ticker, side, evaluated_at);
CREATE INDEX IF NOT EXISTS evaluations_run ON evaluations (run_id, category);
"""


class DB:
    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # Columns added after version 1. A database saved by an older run gets
        # them here, so the cloud's saved copy keeps working.
        self._add_columns("bet_results", {"kind": "TEXT", "legs": "INTEGER"})
        self._add_columns("bet_markets", {"mve_collection": "TEXT", "legs_json": "TEXT"})
        self._add_columns("picks", {"tier": "TEXT"})          # NULL/'edge' = pick, 'likely' = small gain
        self._add_columns("bet_results", {"bid_now": "REAL"})  # what an open bet sells for right now
        # The market's own question, and when it settled or you last traded it.
        self._add_columns("bet_results", {"title": "TEXT", "at": "TEXT"})
        # Dec 27 (audit fix 3): when you first bought, kept for good (not the last trade).
        self._add_columns("bet_results", {"bought_at": "TEXT"})
        # Dec 27 (audit fix 6): the app pick's own price, to split bets bought near it from the rest.
        self._add_columns("bet_results", {"app_price": "REAL"})
        self._add_columns("bet_markets", {"title": "TEXT"})
        self._add_columns("pick_marks", {"volume": "REAL"})  # contracts traded so far
        # Dec 27 (audit fix 2): Kalshi's injury-protected twin of a player bet and its Yes price.
        self._add_columns("pick_marks", {"twin_ticker": "TEXT", "twin_yes_ask": "REAL"})
        self._add_columns("props_lines", {"alt": "INTEGER"})  # 1 = from a book's other lines, not its main one
        self._add_columns("evaluations", {"odds_at": "TEXT"})  # props: when the sportsbook odds were read
        self._add_columns("picks", {"odds_at": "TEXT"})        # ...for the run that first showed the pick
        # Dec 24 (her yes): Kalshi's price to sell the pick's side when it was first logged, so the
        # buy-sell gap can be checked for player props the way it was for hourly weather.
        self._add_columns("picks", {"sell_price": "REAL"})
        # Dec 28 (4-part plan, her yes): the frozen rule set a pick was first saved under. Written only
        # by the INSERTs that first save a pick (pipeline.record, topup); no UPDATE ever sets it.
        self._add_columns("picks", {"rule_set": "TEXT"})
        from . import closing
        closing.use_db(self)   # game start times for the hours-before-tip rule

    def _add_columns(self, table, cols):
        have = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols.items():
            if name not in have:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
        self.conn.commit()

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def x(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        return cur.lastrowid

    def many(self, sql, rows):
        self.conn.executemany(sql, rows)

    def commit(self):
        self.conn.commit()

    def start_run(self, now_iso, kind):
        rid = self.x("INSERT INTO runs (started_at, kind) VALUES (?, ?)", (now_iso, kind))
        self.commit()
        return rid

    def finish_run(self, run_id, notes):
        self.x("UPDATE runs SET notes=? WHERE id=?", (json.dumps(notes), run_id))
        self.commit()

    def save_raw(self, run_id, now_iso, source, key, obj):
        body = zlib.compress(json.dumps(obj).encode())
        self.x("INSERT INTO raw_responses (run_id, fetched_at, source, key, body) VALUES (?,?,?,?,?)",
               (run_id, now_iso, source, key, body))

    def prune_raw(self, cutoff_iso):
        """Deletes saved raw replies fetched before cutoff_iso and shrinks the
        file. Returns how many were deleted."""
        n = self.conn.execute("DELETE FROM raw_responses WHERE fetched_at < ?", (cutoff_iso,)).rowcount
        self.commit()
        if n:
            self.conn.execute("VACUUM")
        return n

    def load_raw(self, raw_id):
        row = self.q("SELECT body FROM raw_responses WHERE id=?", (raw_id,))
        return json.loads(zlib.decompress(row[0]["body"])) if row else None
