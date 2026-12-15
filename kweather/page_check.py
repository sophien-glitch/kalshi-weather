"""Page check (Dec 14, her ask: "Do we need to build regression tests?"): after the page is
built, check it doesn't disagree with itself. Runs on every update and in the tests:

1. Every kind of pick on Bet now has its own row on Record (Practice, Kinds on Bet now).
2. A pick card's tag (Ahead, Behind, Your call, Too new to judge) and its Record row agree.
3. The shares on a pick card match the shares its Record row says; only Ahead kinds get more
   than 1 (Dec 15, her rule: 100+ Bet now picks in 3 weeks, up after fees).
4. No practice-only pick sits on Bet now (Dec 15).
5. Every combo Build your own shows is logged as practice, so Record counts it.

Problems print in the run log by kind only (like "NBA threes No"), never her bets.
"""
import re


def _key(c):
    """The Record row a card belongs under (learning.pick_group)."""
    if c.get("tier") in ("smaller", "eight"):
        return f"tier|{c['tier']}"
    if c["category"] in ("weather", "combo"):
        return c["category"]
    if c["category"] == "sports":
        return f"sports|{c['series']}"
    return f"props|{c['series']}|{c['side']}"


def _name(c):
    from .learning import kind_name
    return kind_name(_key(c))


def check(g, db=None):
    """A list of plain problems; empty when the page agrees with itself."""
    a = (g or {}).get("_audit") or {}
    cards, record = a.get("cards") or [], a.get("record") or {}
    problems = []
    seen = set()
    for c in cards:
        if c["pane"] != "now" or c["category"] not in ("props", "sports", "weather", "combo"):
            continue
        name = _name(c)
        if c.get("practice") and c["card"] in ("pick", "small", "likely"):
            if ("practice", name) not in seen:
                problems.append(f"{name} is practice only but shows on Bet now")
                seen.add(("practice", name))
            continue
        if c["card"] != "pick":
            continue
        key = _key(c)
        if key not in record:
            if name not in seen:
                problems.append(f"{name} is on Bet now but has no row on Record")
                seen.add(name)
            continue
        verdict = record[key]
        label = c.get("label") or "Too new to judge"
        if not verdict.startswith(label):
            problems.append(f"{name}: card says {label}, Record says '{verdict}'")
        if "n" in c:
            if label != "Ahead" and c["n"] != 1:
                problems.append(f"{name}: {label} but the card says {c['n']} shares")
            m = re.search(r"(up to )?(\d+) shares?", verdict)
            if m:
                most = int(m.group(2))
                if c["n"] > most:
                    problems.append(f"{name}: card says {c['n']} shares, Record says {m.group(0)}")
                elif not m.group(1) and not c.get("other_warn") and c["n"] != most:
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
