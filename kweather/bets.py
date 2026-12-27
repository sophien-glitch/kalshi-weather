"""Your real bets: read from bets.csv (and, if you turn it on, a Kalshi
account-history export), matched to Kalshi markets, and graded from Kalshi's
own settled result, after fees.

Read-only like the rest of the app: it looks up public market data by ticker
or by city and day, and (only if you set a view-only key) reads your own fills
and settlements. It can't place, change or cancel a bet. bets.csv is the record; every run re-grades it from
scratch, so nothing here depends on the saved database surviving.
"""
import csv
import hashlib
import io
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

from .fees import taker_fee_total
from .kinds import KINDS, Kinds, is_combo_ticker, same_market, series_of
from .model import label_range, yes_range
from .sources.kalshi import MONTHS, event_date, parse_market

MONTH_NAMES = {v: k for k, v in MONTHS.items()}
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{2,80}$")
COLUMNS = ["day", "city", "range", "side", "price", "contracts", "fees", "sold_price", "ticker", "note"]


# ---------- reading what you typed ----------

def parse_price(text):
    """Cents per contract. "31", "31c", "31¢" -> 0.31; "0.31", "$0.31", ".31" -> 0.31."""
    s = (text or "").strip().lower().replace("$", "").replace("¢", "").replace("c", "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    if not ("." in s and v < 1):  # "0.31" is already dollars; anything else is cents
        v = v / 100
    return v if 0 < v < 1 else None


def parse_money(text):
    """Dollars, for the optional fees column: "0.15", "$0.15", "15c" -> 0.15."""
    s = (text or "").strip().lower().replace("$", "")
    if not s:
        return None
    cents = s.endswith("c") or s.endswith("¢")
    s = s.rstrip("c¢").strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return v / 100 if cents else v


def parse_count(text):
    s = (text or "").strip().replace(",", "")
    try:
        v = float(s)
    except ValueError:
        return None
    return int(v) if v > 0 and v == int(v) else None


def parse_side(text):
    s = (text or "").strip().lower()
    return {"yes": "yes", "y": "yes", "no": "no", "n": "no"}.get(s)


def parse_day(text, today):
    """2026-11-20, 11/20/2026, 11/20/26, 11/20 or Nov 20."""
    s = (text or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    for fmt in ("%m/%d", "%b %d", "%B %d"):
        try:
            d = datetime.strptime(s, fmt).date().replace(year=today.year)
        except ValueError:
            continue
        # "1/2" typed in late December means next January, "12/30" typed in January means last year
        if d > today + timedelta(days=60):
            d = d.replace(year=d.year - 1)
        elif d < today - timedelta(days=300):
            d = d.replace(year=d.year + 1)
        return d
    return None


def find_city(text, cities):
    s = re.sub(r"[^a-z]", "", (text or "").lower())
    if not s:
        return None
    for c in cities:
        name = re.sub(r"[^a-z]", "", c["name"].lower())
        initials = "".join(w[0] for w in c["name"].lower().split())
        if s in (name, c["series"].lower(), c["station"].lower(), initials, initials + "c"):
            return c
        if len(s) >= 3 and name.startswith(s):
            return c
    return None


def user_range(text):
    """What you typed for the range -> ("between", lo, hi) | ("above", n) | ("below", n).
    Takes Kalshi's own label too: "56° to 57°", "57° or above"."""
    s = (text or "").lower().replace("º", "°").replace("–", "-").replace("—", "-").strip()
    nums = re.findall(r"-?\d+(?:\.\d+)?", s)
    up = any(w in s for w in ("above", "higher", "more", "over", "+", ">"))
    down = any(w in s for w in ("below", "lower", "less", "under", "<"))
    if len(nums) == 1 and up != down:
        return ("above" if up else "below", float(nums[0]))
    rng = label_range(s)
    if rng and rng[0] is not None and rng[1] is not None:
        return ("between", rng[0], rng[1])
    return None


def market_shape(m):
    rng, _ = yes_range(m)
    if not rng:
        return None
    lo, hi = rng
    if lo is not None and hi is not None:
        return ("between", lo, hi)
    if lo is not None:
        return ("above", lo)
    if hi is not None:
        return ("below", hi)
    return None


def match_range(typed, markets):
    """Finds the one market your range means, or (None, reason)."""
    want = user_range(typed)
    if not want:
        return None, f"couldn't read the range '{typed}' (try 56-57, 57 or above, 48 or below)"
    shaped = [(market_shape(m), m) for m in markets]
    if want[0] == "between":
        hits = [m for sh, m in shaped if sh and sh[0] == "between" and sh[1] == want[1] and sh[2] == want[2]]
    else:
        # Each day has one top range and one bottom range, so the side picks it;
        # the number has to be within a degree of Kalshi's label.
        hits = [m for sh, m in shaped if sh and sh[0] == want[0] and abs(sh[1] - want[1]) <= 1]
    if len(hits) == 1:
        return hits[0], None
    def order(x):
        sh = x[0]
        if not sh:
            return (2, 0)
        return (0, -1e9) if sh[0] == "below" else (1, 1e9) if sh[0] == "above" else (0, sh[1])
    labels = ", ".join(m["label"] for sh, m in sorted(shaped, key=order))
    return None, f"no range matches '{typed}'. Ranges that day: {labels}"


# ---------- the rows ----------

def _row_key(source, n, row):
    raw = source + "|" + str(n) + "|" + "|".join(str(row.get(c) or "") for c in COLUMNS)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def read_bets_csv(path):
    """Returns (rows, problems). Blank lines and lines starting with # are skipped.
    Each row keeps its line number so problems can point at it."""
    if not path or not os.path.exists(path):
        return [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    lines = text.splitlines()
    kept = [(i + 1, ln) for i, ln in enumerate(lines) if ln.strip() and not ln.lstrip().startswith("#")]
    if not kept:
        return [], []
    header = next(csv.reader([kept[0][1]]))
    header = [h.strip().lower() for h in header]
    missing = [c for c in ("day", "city", "range", "side", "price", "contracts") if c not in header]
    if missing and "ticker" not in header:
        return [], [f"bets.csv: the first line needs the column names ({', '.join(COLUMNS)}). "
                    f"Missing: {', '.join(missing)}."]
    rows = []
    for n, ln in kept[1:]:
        vals = next(csv.reader([ln]))
        if len(vals) > len(header) and header[-1] == "note":
            # a comma typed inside the note: keep it as part of the note
            vals = vals[:len(header) - 1] + [",".join(vals[len(header) - 1:])]
        row = {h: (vals[i].strip() if i < len(vals) else "") for i, h in enumerate(header)}
        row["_line"] = n
        row["_source"] = "bets.csv"
        rows.append(row)
    return rows, []


def read_kalshi_export(cfg, root):
    """Optional. Reads the CSV you download from Kalshi, using the column
    names you map in config.yaml (bets: kalshi_export). It never guesses a
    column: if a mapped name isn't in the file, it says so and reads nothing."""
    ex = (cfg.get("bets") or {}).get("kalshi_export") or {}
    fname = (ex.get("file") or "").strip()
    if not fname:
        return [], []
    path = fname if os.path.isabs(fname) else os.path.join(root, fname)
    if not os.path.exists(path):
        return [], [f"Kalshi export: {fname} isn't in the folder yet."]
    cols = ex.get("columns") or {}
    need = ("ticker", "side", "price", "contracts")
    if not all((cols.get(k) or "").strip() for k in need):
        return [], ["Kalshi export: fill in the column names under bets > kalshi_export > columns "
                    "in config.yaml (ticker, side, price, contracts) before it can be read."]
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = [h.strip() for h in (reader.fieldnames or [])]
        mapped = {k: v.strip() for k, v in cols.items() if (v or "").strip()}
        absent = [v for v in mapped.values() if v not in headers]
        if absent:
            return [], [f"Kalshi export: column(s) {', '.join(absent)} not found. "
                        f"The file's columns are: {', '.join(headers)}."]
        flt = ex.get("only_rows_where") or {}
        fcol, fval = (flt.get("column") or "").strip(), (flt.get("equals") or "").strip()
        if fcol and fcol not in headers:
            return [], [f"Kalshi export: filter column {fcol} not found."]
        rows = []
        for i, r in enumerate(reader, start=2):
            r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
            if fcol and r.get(fcol, "").lower() != fval.lower():
                continue
            row = {"ticker": r.get(mapped["ticker"], ""), "side": r.get(mapped["side"], ""),
                   "price": r.get(mapped["price"], ""), "contracts": r.get(mapped["contracts"], ""),
                   "fees": r.get(mapped.get("fees", ""), "") if mapped.get("fees") else "",
                   "day": "", "city": "", "range": "", "sold_price": "", "note": "",
                   "_line": i, "_source": "Kalshi export"}
            rows.append(row)
    return rows, []


# ---------- grading ----------

def bet_pnl(side, price, contracts, result, fees):
    """(status, profit in dollars). result is Kalshi's 'yes' or 'no'."""
    won = result == side
    gross = contracts * (1 - price) if won else -contracts * price
    return ("won" if won else "lost"), gross - fees


class Resolver:
    """Looks markets up once per run and keeps what it learns in the database,
    so a settled day is never fetched again."""

    def __init__(self, db, kalshi, now_iso, kinds=None):
        self.db, self.kalshi, self.now_iso = db, kalshi, now_iso
        self.kinds = kinds or Kinds(db, kalshi)
        self.fetched = set()
        # Dec 26: markets read from Kalshi in this run, with their live prices. A second look at the
        # same market (grading checks the result first, then builds the row) used to get the saved
        # copy, which has no prices, so open bets lost their sell price.
        self.live = {}
        self.unreachable = None
        self.backfilled = 0

    def _save(self, m):
        self.db.x("""INSERT OR REPLACE INTO bet_markets (ticker, event_ticker, label, strike_type, floor,
                     cap, status, result, expiration_value, fetched_at, market_date, mve_collection,
                     legs_json, title) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (m["ticker"], m["event_ticker"], m["label"], m["strike_type"], m["floor"], m["cap"],
                   m["status"], m["result"], m["expiration_value"], self.now_iso,
                   m["market_date"].isoformat() if m["market_date"] else None,
                   m.get("mve_collection"), json.dumps(m.get("legs") or []), m.get("title")))
        if m["result"] in ("yes", "no"):
            self.db.x("INSERT OR REPLACE INTO settlements VALUES (?,?,?,?,?)",
                      (m["ticker"], m["event_ticker"], m["result"], m["expiration_value"], self.now_iso))

    def _cached(self, where, args):
        out = []
        for r in self.db.q(f"SELECT * FROM bet_markets WHERE {where}", args):
            out.append({"ticker": r["ticker"], "event_ticker": r["event_ticker"], "label": r["label"],
                        "strike_type": r["strike_type"], "floor": r["floor"], "cap": r["cap"],
                        "status": r["status"], "result": r["result"],
                        "expiration_value": r["expiration_value"],
                        "market_date": date.fromisoformat(r["market_date"]) if r["market_date"] else None,
                        "mve_collection": r["mve_collection"], "title": r["title"],
                        "legs": json.loads(r["legs_json"]) if r["legs_json"] else [],
                        # Saved before combos were tracked: legs not known yet.
                        "_legs_unknown": r["legs_json"] is None})
        return out

    def event(self, event_ticker):
        cached = self._cached("event_ticker=?", (event_ticker,))
        if cached and all(m["result"] in ("yes", "no") for m in cached):
            return cached
        if event_ticker not in self.fetched and not self.unreachable:
            self.fetched.add(event_ticker)
            try:
                ms = [parse_market(m) for m in self.kalshi.event_markets(event_ticker)]
                for m in ms:
                    self._save(m)
                    self.live[m["ticker"]] = m
                if ms:
                    return ms
            except Exception as e:
                self.unreachable = str(e)
        return cached

    def market(self, ticker):
        if ticker in self.live:
            return self.live[ticker]
        cached = self._cached("ticker=?", (ticker,))
        if cached and cached[0]["result"] in ("yes", "no") and not (
                cached[0]["_legs_unknown"] and is_combo_ticker(ticker)):
            # Saved before the market's question was kept: look it up again, a
            # batch per run so a big history doesn't hit Kalshi all at once.
            if cached[0]["title"] or self.backfilled >= 150 or self.unreachable:
                return cached[0]
            self.backfilled += 1
        if ticker not in self.fetched and not self.unreachable:
            self.fetched.add(ticker)
            try:
                m = parse_market(self.kalshi.market(ticker))
                if m.get("ticker"):
                    self._save(m)
                    self.live[ticker] = m
                    return m
            except Exception as e:
                if getattr(e, "status", None) == 404:
                    # Dec 26 (her "Yes to all"): an older settled market moves to Kalshi's archive.
                    try:
                        if hasattr(self.kalshi, "historical_market"):
                            m = parse_market(self.kalshi.historical_market(ticker))
                            if m.get("ticker"):
                                self._save(m)
                                self.live[ticker] = m
                                return m
                    except Exception:
                        pass
                    return cached[0] if cached else None
                self.unreachable = str(e)
        return cached[0] if cached else None


def _event_ticker(series, d):
    return f"{series}-{d.year % 100:02d}{MONTH_NAMES[d.month]}{d.day:02d}"


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _fill_time(f):
    t = f.get("created_time")
    if t:
        try:
            return datetime.fromisoformat(str(t).replace("Z", "+00:00"))
        except ValueError:
            pass
    ts = f.get("ts")
    if ts:
        ts = float(ts)
        return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, tz=timezone.utc)
    return None


def _et_day(t):
    return (t - timedelta(hours=5)).date().isoformat() if t else None


def _outcome(f):
    """Which way a fill moved you: 'yes' for buy-yes or sell-no, 'no' for buy-no
    or sell-yes. Uses outcome_side, falling back to the older side/action pair."""
    o = f.get("outcome_side")
    if o in ("yes", "no"):
        return o
    side, action = f.get("side"), f.get("action")
    if side in ("yes", "no") and action in ("buy", "sell"):
        return side if action == "buy" else ("no" if side == "yes" else "yes")
    b = f.get("book_side")
    return "yes" if b == "bid" else "no" if b == "ask" else None


def account_bets(account, res, cities, now_utc, days):
    """Your real bets straight from Kalshi (view-only key): one row per market.

    Profit is worked out from every fill in the market plus the final result.
    Counting in Yes terms (holding a No is the same as being short a Yes plus
    $1), a fill toward Yes costs its Yes price, a fill toward No pays its Yes
    price, and at settlement each net Yes is worth $1 if Yes won. That gets buys,
    sells before settlement and fees right, which Kalshi's settlement record
    alone doesn't (its cost covers contracts you'd already sold).
    Markets whose trades go back further than Kalshi lets the app read are
    marked 'partial' and left out of the totals rather than guessed."""
    since = (now_utc - timedelta(days=days)).timestamp()
    settlements = account.settlements(since)
    # Fills start a month earlier, so bets placed before the window still add up.
    fills = account.fills(since - 30 * 86400)
    if hasattr(account, "historical_fills"):
        # Dec 26 (her "Yes to all"): Kalshi moves older fills to its archive, so 71 of her Nov 3
        # bets dropped out of the live list. Add the archived ones, each fill once.
        def fkey(f):
            return f.get("fill_id") or (f.get("trade_id"), f.get("order_id"), f.get("ts") or f.get("created_time"))
        have = {fkey(f) for f in fills}
        try:
            old = account.historical_fills(since - 30 * 86400)
        except Exception:
            old = []
        fills = list(fills) + [f for f in old if fkey(f) not in have]
    per = {}
    for f in fills:
        t = (f.get("ticker") or f.get("market_ticker") or "").upper()
        o = _outcome(f)
        if not t or o is None:
            continue
        n = _f(f.get("count_fp") or f.get("count"))
        y = f.get("yes_price_dollars")
        y = _f(y) if y not in (None, "") else 1 - _f(f.get("no_price_dollars"))
        g = per.setdefault(t, {"net": 0.0, "cash": 0.0, "fee": 0.0, "first": None, "last": None,
                               "yes_n": 0.0, "yes_cost": 0.0, "no_n": 0.0, "no_cost": 0.0})
        if o == "yes":
            g["net"] += n
            g["cash"] -= y * n
            g["yes_n"] += n
            g["yes_cost"] += y * n
        else:
            g["net"] -= n
            g["cash"] += y * n
            g["no_n"] += n
            g["no_cost"] += (1 - y) * n
        g["fee"] += _f(f.get("fee_cost"))
        ft = _fill_time(f)
        if ft and (g["first"] is None or ft < g["first"]):
            g["opened"] = o  # the side of your first trade is the side you bet
        g.setdefault("opened", o)
        if ft:
            g["first"] = ft if g["first"] is None or ft < g["first"] else g["first"]
            g["last"] = ft if g["last"] is None or ft > g["last"] else g["last"]

    def side_price(g, side):
        if side == "yes":
            return g["yes_cost"] / g["yes_n"] if g["yes_n"] else None
        return g["no_cost"] / g["no_n"] if g["no_n"] else None

    def exit_price(g, side):
        # Leaving a Yes means fills toward No (and the reverse).
        if side == "yes":
            return 1 - g["no_cost"] / g["no_n"] if g["no_n"] else None
        return 1 - g["yes_cost"] / g["yes_n"] if g["yes_n"] else None

    out, seen = [], set()
    for s in settlements:
        t = (s.get("ticker") or "").upper()
        if not t or t in seen:
            continue
        seen.add(t)
        held = _f(s.get("yes_count_fp")) - _f(s.get("no_count_fp"))
        result = s.get("market_result")
        r = 1.0 if result == "yes" else 0.0 if result == "no" else (
            _f(s.get("value")) / 100 if s.get("value") is not None else None)
        st = None
        try:
            st = datetime.fromisoformat(str(s.get("settled_time")).replace("Z", "+00:00"))
        except ValueError:
            pass
        g = per.get(t)
        if held > 0.005:
            side = "yes"
        elif held < -0.005:
            side = "no"
        else:
            side = g["opened"] if g else None
        day = st or (g and g["last"])
        if not g or abs(g["net"] - held) > 0.005 or r is None:
            out.append(_account_row(t, side, None, abs(held), 0.0, "partial", None, res, cities, day))
            continue
        pnl = g["cash"] - g["fee"] + held * r
        if abs(held) <= 0.005:
            status, n = "sold", max(g["yes_n"], g["no_n"])
        else:
            status, n = ("won" if (r >= 0.5) == (side == "yes") else "lost"), abs(held)
        row = _account_row(t, side, side_price(g, side), n, g["fee"], status, pnl, res, cities, day)
        row["_final"] = True   # Kalshi listed its payout: the market is settled
        if status == "sold":
            row["sold_price"] = exit_price(g, side)
        elif result not in ("yes", "no") and not row.get("city"):
            # Dec 24 (her yes): Kalshi paid this one out at a set price (it couldn't grade it a
            # win or a loss, like a player who didn't play). Its money counts as it is; the page
            # says Set price and what Kalshi paid, not Won or Lost.
            row["settled_value"] = SET_PRICE + f"{(r if side == 'yes' else 1 - r):.2f}"
        out.append(row)
    for t, g in sorted(per.items()):
        if t in seen:
            continue
        if g["first"] and g["first"].timestamp() < since and abs(g["net"]) <= 0.005:
            continue  # closed out before the window
        r = _market_result(res, t) if abs(g["net"]) > 0.005 else None
        if r is not None:
            # Dec 26 (her yes): Kalshi's settlement list stopped including some older payouts
            # (22 bets from Nov 3 to 4) while their trades were still listed, so they read as
            # open and left the totals. When the market itself has settled, grade it the same
            # way a listed settlement is graded.
            held = g["net"]
            side = "yes" if held > 0 else "no"
            row = _account_row(t, side, side_price(g, side), abs(held), g["fee"],
                               "won" if (r >= 0.5) == (side == "yes") else "lost",
                               g["cash"] - g["fee"] + held * r, res, cities, g["last"])
            row["_final"] = True
            out.append(row)
            continue
        if abs(g["net"]) > 0.005:
            side = "yes" if g["net"] > 0 else "no"
            out.append(_account_row(t, side, side_price(g, side), abs(g["net"]), g["fee"], "open",
                                    None, res, cities, g["last"]))
        else:
            side = g["opened"]
            row = _account_row(t, side, side_price(g, side), max(g["yes_n"], g["no_n"]), g["fee"],
                               "sold", g["cash"] - g["fee"], res, cities, g["last"])
            row["sold_price"] = exit_price(g, side)
            out.append(row)
    for i, row in enumerate(out, start=1):
        row["line"] = i
        # Dec 27 (audit fix 3): when you first bought it, from your earliest fill.
        g = per.get(row.get("ticker"))
        if g and g.get("first"):
            row["bought_at"] = g["first"].isoformat()
    return out


SET_PRICE = "set "   # settled_value prefix for a bet Kalshi paid out at a set price


def _market_result(res, ticker):
    """1.0 or 0.0 when the market itself has settled Yes or No (the app's saved copy, or Kalshi's
    market page), else None. Used for a bet whose payout Kalshi's settlement list no longer shows."""
    if not TICKER_RE.match(ticker or ""):
        return None
    try:
        m = res.market(ticker)
    except Exception:
        return None
    result = (m or {}).get("result")
    return 1.0 if result == "yes" else 0.0 if result == "no" else None


def keep_settled(db, out, now_iso):
    """Dec 26 (her yes): a bet keeps its result once it has settled. Every settled bet is saved in
    bet_kept; on later reads, a saved bet that Kalshi no longer lists, or now lists only as open or
    partial, comes back as it was saved. One row per market, so nothing counts twice."""
    by = {}
    for b in out:
        by[b.get("ticker")] = b
    for b in out:
        if b.pop("_final", False) and b.get("status") in ("won", "lost", "sold") and b.get("ticker"):
            db.x("INSERT OR REPLACE INTO bet_kept (ticker, row_json, kept_at) VALUES (?,?,?)",
                 (b["ticker"], json.dumps(b), now_iso))
    back = 0
    for r in db.q("SELECT ticker, row_json FROM bet_kept"):
        cur = by.get(r["ticker"])
        if cur is not None and cur.get("status") not in ("open", "partial"):
            continue
        try:
            row = json.loads(r["row_json"])
        except ValueError:
            continue
        row.pop("_final", None)
        if cur is not None:
            out[out.index(cur)] = row
        else:
            out.append(row)
        by[r["ticker"]] = row
        back += 1
    db.commit()
    for i, row in enumerate(out, start=1):
        row["line"] = i
    return out, back


def set_price(r):
    """What Kalshi paid a share on the side held, for a bet it paid out at a set price, else None."""
    v = (r["settled_value"] if "settled_value" in r.keys() else None) if hasattr(r, "keys") else None
    if isinstance(v, str) and v.startswith(SET_PRICE):
        try:
            return float(v[len(SET_PRICE):])
        except ValueError:
            return None
    return None


def _account_row(ticker, side, price, contracts, fees, status, pnl, res, cities, when):
    """when: the time it settled, or your last trade on it (a datetime or None)."""
    m = res.market(ticker) if TICKER_RE.match(ticker) else None
    kind = res.kinds.kind(ticker, m)
    city = next((c for c in cities if ticker.startswith(c["series"] + "-")), None)
    note = ("Some of these trades are older than Kalshi lets the app read, so this one is left "
            "out of the totals." if status == "partial" else None)
    return {"key": f"acct-{ticker}", "source": "Kalshi account", "line": 0, "note": note,
            "ticker": ticker, "side": side, "price": price,
            "contracts": int(round(contracts)) if abs(contracts - round(contracts)) < 0.005 else round(contracts, 2),
            "fees": round(fees, 2), "status": status, "pnl": None if pnl is None else round(pnl, 2),
            "label": (m or {}).get("label") or ticker,
            # The day you last traded it (or it settled), not the market's own date:
            # season-long and year-end markets would otherwise all read Dec 31.
            "day": _et_day(when), "at": when.isoformat() if when else None,
            "title": market_title(res, ticker, m),
            "city": city["name"] if city else None,
            "settled_value": (m or {}).get("expiration_value") if city else None, "sold_price": None,
            "kind": kind, "legs": len((m or {}).get("legs") or []) or None,
            "bid_now": _bid_now(m, side) if status == "open" else None}


def market_title(res, ticker, m):
    """The market's own question ("Bitcoin price today at 3pm EST?"), or failing
    that its series' name, so a bet reads as more than a bare range."""
    if m and m.get("title"):
        return m["title"]
    try:
        r = res.db.q("SELECT title FROM series_info WHERE series=?", (series_of(ticker),))
    except Exception:
        return None
    return (r[0]["title"] or None) if r else None


def _bid_now(m, side):
    """What one contract of an open bet sells for right now (the best bid on your side)."""
    if not m:
        return None
    if side == "yes":
        return m.get("yes_bid")
    if m.get("no_bid") is not None:
        return m["no_bid"]
    return None if m.get("yes_ask") is None else round(1 - m["yes_ask"], 4)


def grade_bets(db, kalshi, cfg, now_utc, root, bets_path=None, account=None, environ=None):
    """Re-grades every bet from scratch and stores the results in bet_results.
    With a view-only Kalshi key set, reads your bets from your account;
    otherwise (or if the key doesn't work) from bets.csv.
    Returns a small summary for the run log."""
    bc = cfg.get("bets") or {}
    rate = float(cfg["picks"].get("fee_rate", 0.07))
    now_iso = now_utc.isoformat(timespec="seconds")
    cities = cfg.get("cities") or []
    res = Resolver(db, kalshi, now_iso, Kinds(db, kalshi, cities))
    if account is None and bets_path is None:
        from .sources.kalshi_account import AccountKeyError, KalshiAccount, key_configured
        if key_configured(environ):
            try:
                account = KalshiAccount(kalshi.http, cfg["kalshi"]["base_urls"], environ)
            except AccountKeyError as e:
                account = str(e)
    if account is not None:
        problems = []
        if isinstance(account, str):
            problems.append(f"Kalshi key: {account} Using bets.csv instead.")
        else:
            try:
                out = account_bets(account, res, cities, now_utc, int(bc.get("account_days") or 120))
                out, kept = keep_settled(db, out, now_iso)
                summary = _store(db, out, problems, now_iso, res, source="account")
                summary["kept"] = kept
                try:
                    if hasattr(account, "resting_orders"):
                        summary["waiting_orders"] = save_orders(db, account, kalshi, res, now_iso)
                except Exception as e:
                    summary["notes"].append(f"Couldn't read your waiting orders ({str(e)[:120]}).")
                return summary
            except Exception as e:
                problems.append(f"Couldn't read your Kalshi account ({str(e)[:160]}). Using bets.csv instead.")
        return _grade_csv(db, cfg, root, bets_path, bc, rate, now_utc, now_iso, res, cities, problems)
    return _grade_csv(db, cfg, root, bets_path, bc, rate, now_utc, now_iso, res, cities, [])


def _order_price(o, side):
    v = o.get(f"{side}_price_dollars")
    if v not in (None, ""):
        return _f(v)
    c = o.get(f"{side}_price")
    return _f(c) / 100 if c not in (None, "") else None


def save_orders(db, account, kalshi, res, now_iso):
    """Your orders that haven't filled yet, with what the market asks right now.
    Read only: the app shows them, you change or cancel them in Kalshi."""
    orders = account.resting_orders()
    live = {}
    try:
        live = kalshi.markets_by_ticker([o.get("ticker") for o in orders if o.get("ticker")])
    except Exception:
        pass
    db.x("DELETE FROM waiting_orders")
    for o in orders:
        t, side, action = o.get("ticker"), (o.get("side") or "").lower(), (o.get("action") or "").lower()
        if not t or side not in ("yes", "no") or action not in ("buy", "sell"):
            continue
        left = _f(o.get("remaining_count_fp") or o.get("remaining_count"))
        if left <= 0:
            continue
        m = parse_market(live[t]) if t in live else None
        info = res.market(t) if m is None else m
        title = (market_title(res, t, info) if info else None) or t
        label = (info or {}).get("label")
        if label and label.lower() not in title.lower() and label != t:
            title = f"{title} ({label})"
        bid = ask = None
        if m:
            bid = m["yes_bid"] if side == "yes" else m["no_bid"]
            ask = m["yes_ask"] if side == "yes" else m["no_ask"]
        db.x("INSERT INTO waiting_orders VALUES (?,?,?,?,?,?,?,?,?,?)",
             (t, title, side, action, _order_price(o, side), left, o.get("created_time"), bid, ask, now_iso))
    if hasattr(account, "canceled_orders"):
        try:
            save_unfilled(db, account, res, now_iso)
        except Exception:
            pass   # the waiting orders above still count; the next update tries again
    db.commit()
    return len(orders)


def save_unfilled(db, account, res, now_iso, hours=36):
    """Dec 21 (her "Do it"): buy orders that ended in the last `hours` without filling all the way
    (you cancelled them, or they expired at the event start), with how many shares never filled.
    The page shows them on Skipped through the end of their game day. Read only."""
    try:
        now = datetime.fromisoformat(str(now_iso).replace("Z", "+00:00"))
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
    except ValueError:
        now = datetime.now(timezone.utc)
    rows = account.canceled_orders((now - timedelta(hours=hours)).timestamp())
    db.x("DELETE FROM unfilled_orders")
    for o in rows:
        t, side, action = o.get("ticker"), (o.get("side") or "").lower(), (o.get("action") or "").lower()
        if not t or side not in ("yes", "no") or action != "buy":
            continue
        init = _f(o.get("initial_count_fp") or o.get("initial_count"))
        filled = _f(o.get("fill_count_fp") or o.get("fill_count"))
        left = (init - filled) if init else _f(o.get("remaining_count_fp") or o.get("remaining_count"))
        if left <= 0:
            continue
        info = res.market(t)
        title = (market_title(res, t, info) if info else None) or t
        label = (info or {}).get("label")
        if label and label.lower() not in title.lower() and label != t:
            title = f"{title} ({label})"
        db.x("INSERT INTO unfilled_orders VALUES (?,?,?,?,?,?,?,?,?)",
             (o.get("order_id"), t, title, side, _order_price(o, side), left, o.get("created_time"),
              o.get("last_update_time") or o.get("expiration_time"), now_iso))


def _grade_csv(db, cfg, root, bets_path, bc, rate, now_utc, now_iso, res, cities, problems):
    path = bets_path or os.path.join(root, bc.get("file") or "bets.csv")
    rows, csv_problems = read_bets_csv(path)
    problems = problems + csv_problems
    ex_rows, ex_problems = read_kalshi_export(cfg, root)
    problems += ex_problems
    if rows and ex_rows:
        typed = {(r.get("ticker") or "").upper() for r in rows}
        dup = sorted({r["ticker"].upper() for r in ex_rows if r["ticker"].upper() in typed and r["ticker"]})
        if dup:
            problems.append(f"{len(dup)} market(s) are in both bets.csv and the Kalshi export, "
                            "so those bets may be counted twice.")
    today = (now_utc - timedelta(hours=5)).date()
    out = []
    for row in rows + ex_rows:
        out.append(_grade_one(row, res, cities, today, rate))
    return _store(db, out, problems, now_iso, res, source="csv")


def _store(db, out, problems, now_iso, res, source):
    if res.unreachable:
        problems.append(f"Couldn't reach Kalshi to check some bets ({res.unreachable[:120]}); "
                        "they'll be checked on the next run.")
    picks = {}
    for p in db.q("SELECT ticker, side, price FROM picks ORDER BY created_at"):
        picks.setdefault((p["ticker"], p["side"]), p["price"])
    db.x("DELETE FROM bet_results")
    for b in out:
        k = (same_market(b.get("ticker")), b.get("side"))
        b["followed_pick"] = 1 if k in picks else 0
        b["app_price"] = picks.get(k)
        db.x("""INSERT OR REPLACE INTO bet_results (key, source, line, day, city, label, ticker, side,
                price, contracts, fees, sold_price, status, pnl, settled_value, followed_pick, note,
                problem, graded_at, kind, legs, bid_now, title, at, bought_at, app_price)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             (b["key"], b["source"], b["line"], b.get("day"), b.get("city"), b.get("label"),
              b.get("ticker"), b.get("side"), b.get("price"), b.get("contracts"), b.get("fees"),
              b.get("sold_price"), b["status"], b.get("pnl"), b.get("settled_value"),
              b["followed_pick"], b.get("note"), b.get("problem"), now_iso, b.get("kind"), b.get("legs"),
              b.get("bid_now"), b.get("title"), b.get("at"), b.get("bought_at"), b.get("app_price")))
    db.x("DELETE FROM bet_problems")
    for p in problems:
        db.x("INSERT INTO bet_problems (problem) VALUES (?)", (p,))
    db.commit()
    db.x("DELETE FROM bet_meta")
    db.x("INSERT INTO bet_meta (source, updated_at) VALUES (?, ?)", (source, now_iso))
    db.commit()
    graded = sum(1 for b in out if b["status"] in ("won", "lost", "sold"))
    return {"bets": len(out), "graded": graded, "source": source,
            "partial": sum(1 for b in out if b["status"] == "partial"),
            "pnl": round(sum(b.get("pnl") or 0 for b in out if b["status"] in ("won", "lost", "sold")), 2),
            "notes": list(problems),
            "problems": sum(1 for b in out if b["status"] == "problem") + len(problems)}


def _grade_one(row, res, cities, today, rate):
    src, line = row["_source"], row["_line"]
    b = {"key": _row_key(src, line, row), "source": src, "line": line, "note": row.get("note") or None,
         "status": "problem"}
    where = f"{src} line {line}"
    side = parse_side(row.get("side"))
    price = parse_price(row.get("price"))
    contracts = parse_count(row.get("contracts"))
    b.update(side=side, price=price, contracts=contracts)
    if not side:
        b["problem"] = f"{where}: side should be yes or no (got '{row.get('side')}')"
        return b
    if price is None:
        b["problem"] = f"{where}: price should be what you paid per share, like 31 for 31¢ (got '{row.get('price')}')"
        return b
    if not contracts:
        b["problem"] = f"{where}: contracts should be a whole number (got '{row.get('contracts')}')"
        return b
    sold = None
    if (row.get("sold_price") or "").strip():
        sold = parse_price(row.get("sold_price"))
        if sold is None:
            b["problem"] = f"{where}: sold_price should be cents per share, like 45 (got '{row.get('sold_price')}')"
            return b
    b["sold_price"] = sold

    ticker = (row.get("ticker") or "").strip().upper()
    m = None
    if ticker:
        if not TICKER_RE.match(ticker):
            b["problem"] = f"{where}: '{row.get('ticker')}' doesn't look like a Kalshi ticker"
            return b
        m = res.market(ticker)
        if m is None:
            b["ticker"], b["label"] = ticker, ticker
            if res.unreachable:
                b["status"] = "waiting"
            else:
                b["problem"] = f"{where}: couldn't find market {ticker} on Kalshi"
            return b
        city = next((c for c in cities if ticker.startswith(c["series"] + "-")), None)
        b.update(city=city["name"] if city else None,
                 day=m["market_date"].isoformat() if m.get("market_date") else None)
    else:
        city = find_city(row.get("city"), cities)
        if not city:
            names = ", ".join(c["name"] for c in cities)
            b["problem"] = f"{where}: don't know the city '{row.get('city')}' (use one of: {names})"
            return b
        d = parse_day(row.get("day"), today)
        if not d:
            b["problem"] = f"{where}: couldn't read the day '{row.get('day')}' (try 2026-11-20 or 11/20)"
            return b
        b.update(city=city["name"], day=d.isoformat())
        markets = res.event(_event_ticker(city["series"], d))
        if not markets:
            if res.unreachable:
                b.update(status="waiting", label=row.get("range"))
                return b
            b["problem"] = f"{where}: Kalshi has no {city['name']} market for {d.isoformat()}"
            return b
        m, why = match_range(row.get("range"), markets)
        if not m:
            b["problem"] = f"{where}: {why}"
            return b
    b.update(ticker=m["ticker"], label=m["label"], kind=res.kinds.kind(m["ticker"], m),
             title=market_title(res, m["ticker"], m),
             legs=len(m.get("legs") or []) or None)

    fees_typed = parse_money(row.get("fees"))
    if sold is not None:
        fees = fees_typed if fees_typed is not None else (
            taker_fee_total(price, contracts, rate) + taker_fee_total(sold, contracts, rate))
        b.update(status="sold", fees=round(fees, 2),
                 pnl=round(contracts * (sold - price) - fees, 2))
        return b
    fees = fees_typed if fees_typed is not None else taker_fee_total(price, contracts, rate)
    b["fees"] = round(fees, 2)
    if m.get("result") in ("yes", "no"):
        status, pnl = bet_pnl(side, price, contracts, m["result"], fees)
        b.update(status=status, pnl=round(pnl, 2), settled_value=m.get("expiration_value"))
    else:
        b["status"] = "open"
        b["bid_now"] = _bid_now(m, side)
    return b


OWN_PRICE_SPLIT = 0.70   # Record splits your own bets at this price paid (dollars)


def summary(db):
    rows = db.q("SELECT * FROM bet_results ORDER BY COALESCE(at, day) DESC, day DESC, line DESC")
    done = [r for r in rows if r["status"] in ("won", "lost", "sold")]

    def tot(rs):
        return {"n": len(rs), "won": sum(1 for r in rs if r["status"] == "won" and set_price(r) is None),
                # Won, or sold early for more than it cost: both count as coming out ahead.
                "ahead": sum(1 for r in rs if (r["pnl"] or 0) > 0),
                "pnl": round(sum(r["pnl"] or 0 for r in rs), 2),
                "staked": round(sum((r["price"] or 0) * (r["contracts"] or 0) for r in rs), 2)}

    def by_kind():
        out = []
        for k in KINDS:
            rs = [r for r in done if (r["kind"] or "other") == k]
            if not rs:
                continue
            t = tot(rs)
            # Average price of bets held to the end, per contract: the chance Kalshi's price
            # gave them. Compare it with how often they won.
            settled = [r for r in rs if r["status"] in ("won", "lost")]
            n_c = sum(r["contracts"] or 0 for r in settled if r["price"] is not None)
            paid = sum((r["price"] or 0) * (r["contracts"] or 0) for r in settled if r["price"] is not None)
            t.update(kind=k, avg_price=(paid / n_c) if n_c else None,
                     # share of contracts that paid out (same footing as avg_price)
                     win_rate=(sum(r["contracts"] or 0 for r in settled if r["status"] == "won"
                                   and r["price"] is not None) / n_c) if n_c else None,
                     held=len(settled), sold=len(rs) - len(settled))
            if k == "combo":
                legs = [r["legs"] for r in rs if r["legs"]]
                t["avg_legs"] = sum(legs) / len(legs) if legs else None
            out.append(t)
        return out

    return {"rows": rows, "all": tot(done), "by_kind": by_kind(),
            "followed": tot([r for r in done if r["followed_pick"]]),
            "own": tot([r for r in done if not r["followed_pick"]]),
            # Dec 11: her own bets split by price paid. Under 70c lost most of her money
            # since Nov 20, so Record shows the two halves side by side.
            "own_by_price": {
                "under70": tot([r for r in done if not r["followed_pick"]
                                and r["price"] is not None and r["price"] < OWN_PRICE_SPLIT]),
                "over70": tot([r for r in done if not r["followed_pick"]
                               and r["price"] is not None and r["price"] >= OWN_PRICE_SPLIT])},
            "open": sum(1 for r in rows if r["status"] in ("open", "waiting")),
            "partial": sum(1 for r in rows if r["status"] == "partial"),
            "source": (db.q("SELECT source FROM bet_meta") or [{"source": "csv"}])[0]["source"],
            "updated_at": (db.q("SELECT updated_at FROM bet_meta") or [{"updated_at": None}])[0]["updated_at"],
            "problems": [r["problem"] for r in rows if r["status"] == "problem" and r["problem"]]
            + [p["problem"] for p in db.q("SELECT problem FROM bet_problems")]}
