"""Combos (Kalshi's multivariate markets, like parlays): what the legs say a
combo is worth, next to what Kalshi charges for it.

A combo pays only if every leg wins. If the legs have nothing to do with each
other, its fair chance is the legs' chances multiplied together, each leg's
chance read from the middle of its own Kalshi price. Combo prices come from
market makers quoting on request, and they usually charge more than that
product: that markup is the house edge on a combo. Two exceptions to keep in
mind:
- Legs from the same game move together (a team winning and its quarterback
  throwing for 300 yards), so the product isn't the fair chance. Such combos
  are shown but never made picks.
- A leg with a wide gap between buyers and sellers has no reliable middle, so
  its combo isn't priced.

Two things happen each run:
1. Your open combos (from your view-only key) are priced from their legs, so
   the page shows what the legs say each one is worth now.
2. Recently made combos on Kalshi are scanned; one where Kalshi sells Yes or
   No cheaper than the legs say, after the fee, is logged as a practice pick.
   Expect very few: the scan is there to measure the markup, not to promise
   finds.
Read-only. Nothing is bet.
"""
from datetime import datetime, timedelta, timezone

from .flag import about, evaluate
from .sources.kalshi import parse_market

MODEL_VERSION = "combo-legs-product-v1"
EASTERN = timezone(timedelta(hours=-5))


def leg_chance(leg_market, side, max_spread):
    """The chance one leg wins, from its Kalshi market, or (None, why)."""
    m = leg_market
    if m is None:
        return None, "leg market not found"
    if m.get("result") in ("yes", "no"):
        won = m["result"] == side
        return (1.0 if won else 0.0), None
    bid, ask = m.get("yes_bid"), m.get("yes_ask")
    if bid is None or ask is None or ask <= 0 or bid <= 0 or ask < bid:
        return None, "a leg has no two-sided price"
    if ask - bid > max_spread:
        return None, f"a leg's price gap is {round((ask - bid) * 100)}¢, too wide to read"
    mid = (bid + ask) / 2
    return (mid if side == "yes" else 1 - mid), None


def price_combo(combo, legs_by_ticker, max_spread):
    """Returns {chance, priced, legs, same_game, why, label, last_day}."""
    legs = combo.get("legs") or []
    chance, why, names, days = 1.0, None, [], []
    priced = 0
    for leg in legs:
        lm = legs_by_ticker.get(leg["market_ticker"])
        p, w = leg_chance(lm, leg["side"], max_spread)
        name = (lm or {}).get("label") or leg["market_ticker"]
        names.append(name if leg["side"] == "yes" else f"not {name}")
        if lm and lm.get("expected_expiration"):
            days.append(str(lm["expected_expiration"]))
        if p is None:
            why = why or w
            continue
        priced += 1
        chance *= p
    events = [l["event_ticker"] for l in legs if l.get("event_ticker")]
    label = " + ".join(names)
    if len(label) > 140:
        label = label[:137] + "..."
    return {"chance": chance if legs and priced == len(legs) else None, "priced": priced,
            "legs": len(legs), "same_game": len(set(events)) < len(events), "why": why,
            "label": label, "last_day": _et_day(max(days) if days else combo.get("expected_expiration"))}


def _et_day(ts):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(EASTERN).date().isoformat()
    except ValueError:
        return None


def save_legs(db, ticker, combo, legs_by_ticker, now_iso):
    """Saves each leg's market, side and Kalshi bid and ask, once per combo (the first check wins)."""
    rows = []
    for leg in combo.get("legs") or []:
        lm = legs_by_ticker.get(leg.get("market_ticker")) or {}
        rows.append((ticker, leg.get("market_ticker"), leg.get("side"), lm.get("yes_bid"), lm.get("yes_ask"), now_iso))
    db.many("INSERT OR IGNORE INTO combo_leg_prices VALUES (?,?,?,?,?,?)", rows)
    return len(rows)


def run_combos(up, run_id):
    cc = up.cfg.get("combos") or {}
    out = {"mine": 0, "scanned": 0, "priced": 0, "same_game": 0, "picks": 0, "markup": None}
    if not cc.get("enabled"):
        return out
    max_spread = float(cc.get("max_leg_spread_cents", 6)) / 100
    k = up.kalshi

    # Your open combos, from the bet log (filled in by your view-only key).
    mine_t = [r["ticker"] for r in up.db.q(
        "SELECT ticker FROM bet_results WHERE kind='combo' AND status IN ('open','waiting')") if r["ticker"]]
    combos = {}
    if mine_t:
        try:
            for t, raw in k.markets_by_ticker(mine_t).items():
                combos[t] = dict(parse_market(raw), _mine=True)
        except Exception as e:
            up.problems.append(f"Combos: couldn't read your open combos ({e})")
    out["mine"] = len(combos)

    # Recently made combos on Kalshi.
    if cc.get("scan", True):
        try:
            for raw in k.open_combos(limit=min(1000, int(cc.get("scan_events", 200)))):
                m = parse_market(raw)
                if m["ticker"] and m["ticker"] not in combos and m["legs"] and \
                        (m["status"] or "") in ("active", "open"):
                    combos[m["ticker"]] = dict(m, _mine=False)
        except Exception as e:
            up.problems.append(f"Combos: couldn't scan Kalshi's combos ({e})")
    out["scanned"] = sum(1 for m in combos.values() if not m["_mine"])
    if not combos:
        return out

    leg_tickers = [l["market_ticker"] for m in combos.values() for l in m["legs"]]
    legs_by_ticker = {}
    try:
        legs_by_ticker = {t: parse_market(raw) for t, raw in k.markets_by_ticker(leg_tickers).items()}
    except Exception as e:
        up.problems.append(f"Combos: couldn't read leg prices ({e})")
        return out
    try:
        from .gameday import save_combo_legs
        save_combo_legs(up.db, combos, legs_by_ticker, up.now_iso)
    except Exception as e:
        up.problems.append(f"Game day: couldn't save your combos' legs ({e})")

    candidates, markups = [], []
    for t, m in combos.items():
        p = price_combo(m, legs_by_ticker, max_spread)
        up.db.x("INSERT INTO combo_checks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, up.now_iso, t, 1 if m["_mine"] else 0, p["legs"], p["priced"],
                 1 if p["same_game"] else 0, p["chance"], m["yes_ask"], m["yes_bid"], p["label"]))
        if p["same_game"] or m["_mine"]:
            # Dec 26 (her yes): each leg and its price at the first check, so a same-game combo can
            # still be graded leg by leg after Kalshi stops listing it.
            save_legs(up.db, t, m, legs_by_ticker, up.now_iso)
        if p["chance"] is None:
            continue
        out["priced"] += 1
        if p["same_game"]:
            out["same_game"] += 1
            continue
        if m["yes_ask"] and p["chance"] > 0.005:
            markups.append(m["yes_ask"] / p["chance"])
        if not m["_mine"]:
            candidates.append((m, p))
    if markups:
        markups.sort()
        out["markup"] = markups[len(markups) // 2]  # middle value: Kalshi's Yes price / legs' chance

    # Evaluate the independent-leg combos both ways; keep the best few so the
    # log stays small, plus every pick.
    scored = []
    for m, p in candidates:
        m2 = dict(m, label=p["label"], no_ask_size=m.get("yes_bid_size"))
        n = p["legs"]

        def describe(side, prob, price, fee, ev_c, n=n):
            if side == "yes":
                s = f"The {n} legs' own Kalshi prices put this combo at {about(prob)} to hit"
            else:
                s = f"The {n} legs' own Kalshi prices put this combo at {about(1 - prob)} to hit, so No wins {about(prob)} of the time"
            return (s + f". Kalshi sells {side.title()} at {price * 100:.0f}¢. After the {fee * 100:.1f}¢ "
                    f"fee, that's about {ev_c:.1f}¢ a share on average. The legs are from "
                    "different games, so multiplying their chances is fair, but leg prices move "
                    "fast: check them before trusting this.")

        evs = evaluate(m2, p["chance"], {"fresh": True}, up.cfg["picks"], describe_fn=describe,
                       min_ev_cents=float(cc.get("min_ev_cents", 5)), likely=False)
        best = max((e["ev_cents"] for e in evs if e["ev_cents"] is not None), default=None)
        scored.append((best if best is not None else -999, m2, p, evs))
    scored.sort(key=lambda x: -x[0])
    for i, (best, m2, p, evs) in enumerate(scored):
        keep = i < int(cc.get("log_top", 15)) or any(e["flagged"] for e in evs)
        if not keep:
            continue
        for e in evs:
            out["picks"] += up.record(run_id, "combo", "Combo", m2, p["last_day"] or up.now.date().isoformat(),
                                      e, MODEL_VERSION)
    return out
