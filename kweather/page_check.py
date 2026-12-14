"""Page check (Dec 14, her ask: "Do we need to build regression tests?"): after the page is
built, check it doesn't disagree with itself. Runs on every update and in the tests:

1. Every kind of pick on Bet now has its own row on Record (What to trust).
2. A pick card's "Behind lately" tag and its Record row agree.
3. The shares on a pick card match the shares its Record row says.
4. Every combo Build your own shows is logged as practice, so Record counts it.

Problems print in the run log by kind only (like "NBA threes No"), never her bets.
"""
import re


def _record_key(c, record):
    """The Record row a card belongs under, or None when Record has none."""
    if c["category"] == "weather":
        return "weather" if "weather" in record else None
    if c["category"] == "sports":
        own = f"sports|{c['series']}"
        return own if own in record else ("sports|OTHER" if "sports|OTHER" in record else
                                          ("sports" if "sports" in record else None))
    if c["category"] == "props":
        own = f"props|{c['series']}|{c['side']}"
        if own in record:
            return own
        other = f"props|OTHER|{c['side']}"
        if other in record:
            return other
        return f"props-{c['side']}" if f"props-{c['side']}" in record else None
    return c["category"] if c["category"] in record else None


def _name(c):
    from .learning import kind_name
    if c["category"] == "sports":
        return kind_name(f"sports|{c['series']}")
    if c["category"] == "props":
        return kind_name(f"props|{c['series']}|{c['side']}")
    return c["category"]


def check(g, db=None):
    """A list of plain problems; empty when the page agrees with itself."""
    a = (g or {}).get("_audit") or {}
    cards, record = a.get("cards") or [], a.get("record") or {}
    problems = []
    seen = set()
    for c in cards:
        if c["pane"] != "now" or c["card"] != "pick" or c["category"] not in ("props", "sports", "weather"):
            continue
        key = _record_key(c, record)
        name = _name(c)
        if key is None:
            if name not in seen:
                problems.append(f"{name} is on Bet now but has no row on Record")
                seen.add(name)
            continue
        verdict = record[key]
        own_row = "OTHER" not in key and "|" in key
        if own_row and c.get("weak") != verdict.startswith("Behind lately"):
            problems.append(f"{name}: card {'says' if c.get('weak') else 'does not say'} Behind lately, "
                            f"Record says '{verdict}'")
        if "n" in c:
            if c.get("weak") and c["n"] != 1:
                problems.append(f"{name}: Behind lately but the card says {c['n']} shares")
            m = re.search(r"(up to )?(\d+) shares?", verdict)
            if m and own_row:
                most = int(m.group(2))
                if c["n"] > most:
                    problems.append(f"{name}: card says {c['n']} shares, Record says {m.group(0)}")
                elif not m.group(1) and not c.get("other_warn") and not c.get("weak") and c["n"] != most:
                    problems.append(f"{name}: card says {c['n']} shares, Record says {m.group(0)}")
    shown = a.get("combos") or []
    if shown and db is not None:
        try:
            have = {(r["kind"], r["legs_key"]) for r in db.q("SELECT kind, legs_key FROM built_combos")}
        except Exception:
            have = set()
        missing = [s for s in shown if s not in have]
        if missing:
            problems.append(f"{len(missing)} of {len(shown)} combos shown under Build your own aren't logged as practice")
    return problems


def lines(g, db=None):
    p = check(g, db)
    if not p:
        return ["Page check: card tags, shares, Record rows and combos agree"]
    return ["Page check found problems:"] + [f"  {x}" for x in p]
