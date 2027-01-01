"""Page check (Dec 14, her ask: "Do we need to build regression tests?"): after the page is
built, check it doesn't disagree with itself. Runs on every update and in the tests:

1. Every kind of pick on Bet now has its own row on Record (Practice, Kinds on Bet now).
2. A pick card's tag (Ahead, Behind, Can come back, Losing: move to practice?, Still collecting) and its Record row agree.
3. The shares on a pick card match the shares its Record row says; only Ahead kinds get more
   than 1 (Dec 15, her rule: 100+ Bet now picks in 3 weeks, up after fees).
4. No practice-only pick sits on Bet now (Dec 15).
5. Every combo Build your own shows is logged as practice, so Record counts it.
6. Game day's list for new bets has players whenever the run priced props for today or tomorrow
   (Dec 15: it had none, so new prop bets waited for the next update).

Problems print in the run log by kind only (like "NBA threes No"), never her bets.
"""
import re


def _key(c):
    """The Record row a card belongs under (learning.pick_group). Dec 17: thin-day picks under
    their own kind, and merged kinds (NFL yards No...) under the merged row."""
    from .learning import merge_key
    if c["category"] in ("weather", "combo"):
        return c["category"]
    if c["category"] == "sports":
        return merge_key(f"sports|{c['series']}")
    return merge_key(f"props|{c['series']}|{c['side']}")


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
        if a.get("strict") and c["card"] == "small":
            # Dec 28 (her yes): Bet now is real-money picks only; small picks are on Game day's Watchlist.
            if ("small", name) not in seen:
                problems.append(f"{name}: a small pick shows on Bet now, but it belongs on Game day's Watchlist")
                seen.add(("small", name))
            continue
        if c.get("practice") and c["card"] in ("pick", "small", "likely"):
            if ("practice", name) not in seen:
                problems.append(f"{name} is practice only but shows on Bet now")
                seen.add(("practice", name))
            continue
        if c["card"] == "likely":
            # Jan 1 (her yes to the drawing): small-gain cards follow the same share rule, so only
            # an Ahead kind gets more than 1.
            if "n" in c and c["n"] != 1 and (c.get("label") or "Still collecting") != "Ahead":
                if ("likely", name) not in seen:
                    problems.append(f"{name}: {c.get('label') or 'Still collecting'} but a small-gain card says {c['n']} shares")
                    seen.add(("likely", name))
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
        label = c.get("label") or "Still collecting"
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
    if db is not None:
        problems += _catalog_check(db)
    return problems


def catalog_problems(cat, props_priced):
    """Game day adds a bet placed between updates from its list of today's games and players. On a
    night the run priced props, that list must have players."""
    if props_priced and not ((cat or {}).get("p")):
        return [f"Game day can't add new prop bets: {props_priced} props priced but none in its list"]
    return []


def _catalog_check(db):
    try:
        from datetime import datetime, timezone
        from . import gameday
        data = gameday.load(db) or {}
        if "cat" not in data:
            return []
        today = datetime.now(timezone.utc).astimezone(gameday.EASTERN).date()
        n = sum(1 for _t, info in gameday._catalog_markets(db, today) if info.get("kind") == "prop")
        return catalog_problems(data.get("cat"), n)
    except Exception:
        return []


def lines(g, db=None):
    p = check(g, db)
    if not p:
        return ["Page check: card tags, shares, Record rows and combos agree"]
    return ["Page check found problems:"] + [f"  {x}" for x in p]


# Dec 16 (text audit, her yes): the words on the page, checked at every update. Old wording from
# earlier designs kept coming back; this fails the check when any of it shows again.
RETIRED = ("Your call", "more passed. Showing the", "every pick that clears the bar shows", "Small picks don't show on Bet now", "Too new to judge", "Bet now kind", "practice kind", "Close to a verdict", "contract", "Last game day", "picks to go", "are in gray", "Picks from 8¢", "Bar raised", "lost money so far", "Behind lately",
           "Yes prop picks are practice only", "hidden: practice only", "each hourly update",
           "new bets show at the next update", "Give it about", "checks once an hour", "about once an hour",
           "Today's practice-only picks", "+0.0¢", "−0.0¢", "-0.0¢", "Sports (single)",
           "I ask you before it goes back", "Go small or skip it", "behind after fees with 36",
           "Enough to judge", "The bar fills",
           # Dec 16 (her ask): plain names for the thin-day lines, no share advice on cut-price cards.
           "Full picks", "Smaller bets on thin days", "Paused smaller-bet types", "a full pick",
           "1 share only, or skip it", "1 share for now", "Keep it small",
           # Dec 17 (her yes): thin-day picks count under their own kind; no rows or step-up of their own.
           "Thin-day picks, app expects", "Stepped up to", "level off under 100 picks in 3",
           # Dec 20 (her yes): Reflect's overnight lines say what moved, not what last night earned.
           "a share last night, now", "picks last night, now",
           # Dec 20 (her "Build it"): cards lead with what a win makes; the average says "on average".
           "You'd gain about", "You\u2019d gain about", "Expected gain a share", "expected gain a share")
# Dec 16 (her ask): no "See all" / "Show older" style folds; a list shows in full or says why it's capped.
_SEE_ALL = re.compile(r"<summary[^>]*>\s*(See all|See more|Show (?:\d+ )?older|\d+ more\b|All \d+ kinds)", re.I)
_MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
                                       "Nov", "Dec"), 1)}


def page_text(html):
    """The words a reader sees: no scripts, styles or tags; entities turned back into characters.
    Hidden parts stay in, so a sentence the page shows only sometimes is checked too."""
    import html as _h
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", html or "", flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", _h.unescape(t))


def _record_heads(html):
    """Section names a "Record › ..." pointer may name: Record's headings, folds and labels."""
    import html as _h
    i = html.find("id='record'")
    rec = html[i:] if i >= 0 else html
    heads = re.findall(r"<div class='lbl2?'>(.*?)</div>|<h3[^>]*>(.*?)</h3>|<summary[^>]*>(.*?)</summary>", rec, re.S)
    out = set()
    for parts in heads:
        for x in parts:
            if x:
                out.add(re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", x))).strip())
    return out


def betnow_cards(html):
    """How many cards the page puts under Bet now, across every day, as built (before the live
    script dims or moves any)."""
    n = 0
    for chunk in (html or "").split("<div class='sortable notbet' data-pane='picks:now'>")[1:]:
        n += chunk.split("<div class='sortable bet'", 1)[0].count("<details class='pick prow")
    return n


_MORE_LINE = re.compile(r"Showing the (\d+) likeliest(?:, (\d+) with a bigger gain)?(?: and (\d+) with a bigger gain)?"
                        r"(?: and (\d+) kept after (?:its game|their games) started)?\. (\d+) more passed")


def more_line_problems(html, more=None):
    """Dec 31 (her "Build both"): the Bet now line that says how many more passed names every
    card: its numbers add up to the cards on Bet now, and "more" is the app's own count."""
    import html as _h
    m = re.search(r"<p class='sub morenote'[^>]*>(.*?)</p>", html or "", re.S)
    if not m:
        return []
    line = _h.unescape(m.group(1))
    cards = betnow_cards(html)
    got = _MORE_LINE.search(line)
    if not got:
        return [f"the Bet now line doesn't read as expected: '{line[:120]}'"]
    likeliest, b1, b2, kept, left = (int(x) if x else 0 for x in got.groups())
    out = []
    if likeliest + b1 + b2 + kept != cards:
        out.append(f"the Bet now line names {likeliest + b1 + b2 + kept} cards but Bet now shows {cards}")
    if more is not None and left != int(more):
        out.append(f"the Bet now line says {left} more passed but the app has {int(more)}")
    return out


def text_problems(html, today=None, practice_open=None, waiting=None, more=None):
    """Plain problems with the page's words; empty when they read right.
    practice_open: the open practice-only picks the Picks line counts. waiting: (total, [parts]).
    more: how many likely picks passed beyond Bet now's cap (gather's likely_more)."""
    from datetime import date
    today = today or date.today()
    words = page_text(html)
    low = words.lower()
    problems = []
    for bad in RETIRED:
        if bad.lower() in low:
            problems.append(f"old wording on the page: '{bad}'")
    for m in _SEE_ALL.finditer(html or ""):
        problems.append(f"a fold hides part of a list: '{m.group(1)}'")
    if re.search(r"\b[Aa]dd 0 more\b", words):
        problems.append("a card says 'Add 0 more'")
    if re.search(r"\bfell 0¢", words):
        problems.append("a card says 'fell 0¢'")
    # Dec 16 (her ask): each Record › Practice group heading counts the kinds under it, and none is folded.
    for chunk in (html or "").split("<div class='kgroup' data-n='")[1:]:
        want = int(chunk.split("'", 1)[0])
        shown = re.search(r"· (\d+)</div>", chunk)
        rows = chunk.split("<div class='kgroup'", 1)[0].count("<div class='vrow kbar'>")
        if rows != want or not shown or int(shown.group(1)) != want:
            problems.append(f"a Practice group says {shown.group(1) if shown else '?'} kinds but shows {rows}")
    heads = _record_heads(html)
    for m in re.finditer(r"Record › ([^.›]+?)(?: › ([^.›]+?))?(?:\.|$)", words):
        for part in (m.group(1), m.group(2)):
            if part and not any(h == part.strip() or h.startswith(part.strip() + " ") for h in heads):
                problems.append(f"'Record › ...' names a section that isn't there: '{part.strip()}'")
    for m in re.finditer(r"\b(?:[Ss]ince|[Ss]tarted|[Cc]ounting since) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
                         r"(\d{1,2})\b", words):
        mo, d = _MONTHS[m.group(1)], int(m.group(2))
        yr = today.year - (1 if mo > today.month + 1 else 0)
        try:
            when = date(yr, mo, d)
        except ValueError:
            continue
        if when > today:
            problems.append(f"a date in the future: '{m.group(0)}'")
    for m in re.finditer(r"pretend[^.]{0,40}?\b([2-9]|\d{2,}) shares", words):
        problems.append(f"a practice line isn't at 1 share: '{m.group(0)}'")
    # Dec 26 (her "Let's do all the things you suggest"): practice is graded at Kalshi's real price, so
    # the page never calls it pretend (her Dec 21 words: no "pretend" vs practice distinction).
    for m in re.finditer(r"\b[Pp]retend\w*", words):
        problems.append(f"says pretend; practice is at Kalshi's real price: '{words[max(0, m.start() - 30):m.end() + 30]}'")
    if practice_open is not None:
        m = re.search(r"(\d+) practice-only picks? still to play", words)
        r = re.search(r"Open practice picks · (\d+)", words)
        got = {int(x.group(1)) for x in (m, r) if x}
        if practice_open and got != {practice_open}:
            problems.append(f"open practice picks disagree: Picks/Record say {sorted(got)}, the app has {practice_open}")
    if waiting is not None:
        total, parts = waiting
        if total != sum(parts):
            problems.append(f"Still waiting says {total} but its parts add to {sum(parts)}")
        m = re.search(r"Still waiting · (\d+)", words)
        if m and int(m.group(1)) != total:
            problems.append(f"Still waiting shows {m.group(1)} but the app has {total}")
    problems += more_line_problems(html, more)
    return problems


def text_lines(html, g=None, cfg=None, today=None):
    """For the run log: counts and phrases only, never her bets."""
    po = wt = None
    if today is None:   # the page's own day: the update's start, Eastern
        from datetime import datetime
        from zoneinfo import ZoneInfo
        try:
            today = datetime.fromisoformat(g["run"]["started_at"]).astimezone(ZoneInfo("America/New_York")).date()
        except Exception:
            today = datetime.now(ZoneInfo("America/New_York")).date()
    if g is not None and cfg is not None:
        try:
            from .digest import waiting_split
            ws = waiting_split(g, cfg, today)
            po = len(ws["practice"])
            wt = (len(g.get("waiting") or []), [len(ws["practice"]), len(ws["live"]), len(ws["over"])])
        except Exception:
            pass
    more = (g or {}).get("likely_more") if isinstance(g, dict) else None
    p = text_problems(html, today, po, wt, more)
    if not p:
        return ["Words check: no old wording, pointers and counts agree"]
    return ["Words check found problems:"] + [f"  {x}" for x in p]


# Dec 27 (her yes): the tab check. Picks, Reflect and Record are built from the same update, so a
# practice kind must read the same on each. Any disagreement stops the update from publishing (run.py
# writes output/HOLD; the publish step sees it), and the log names only the kind, never her bets.
HOLD_FILE = "HOLD"


def _section(html, sid):
    i = (html or "").find(f"<section id='{sid}'>")
    if i < 0:
        return ""
    j = html.find("</section>", i)
    return html[i:j if j > 0 else len(html)]


def _clean(x):
    import html as _h
    return re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", x or ""))).strip()


def _record_practice(html):
    """{kind name: (label, 'won X of N' or '')} for each row under Record's practice-kind section."""
    rec = _section(html, "record")
    i = rec.find("Could a practice-only kind come back?")
    if i < 0:
        return {}
    j = rec.find("<div class='lbl'>", i + 10)
    part = rec[i:j if j > 0 else len(rec)]
    out = {}
    for m in re.finditer(r"<div class='vrow kbar'><span class='prm'><span class='khead'><span class='prt'>(.*?)</span>"
                         r"<span class='ktag[^']*'>(.*?)</span></span><span class='prsub'>(.*?)</span>", part, re.S):
        won = re.search(r"won [\d,]+ of [\d,]+", _clean(m.group(3)))
        out[_clean(m.group(1))] = (_clean(m.group(2)), won.group(0) if won else "")
    return out


def _picks_practice(html):
    """[(name, label)] from the practice list in Picks › How this works (the first .pkinds card)."""
    pk = _section(html, "picks")
    i = pk.find("<div class='card list pkinds'>")
    if i < 0:
        return []
    j = pk.find("<div class='ghead'>", i)
    card = pk[i:j if j > 0 else len(pk)]
    return [(_clean(a), _clean(b)) for a, b in
            re.findall(r"<span class='pkn'>(.*?)</span><span class='pkl'>(.*?)</span>", card, re.S)]


def tab_problems(html):
    """Plain problems where Picks or Reflect say something different from Record about a practice
    kind on the same page; empty when the tabs agree. Names kinds only."""
    rec = _record_practice(html)
    if not rec:
        return []
    problems = []
    picks = _picks_practice(html)
    if picks:
        seen = {n for n, _ in picks}
        for n, lab in picks:
            if n not in rec:
                problems.append(f"Picks lists {n} as practice only, but Record has no practice row by that name")
            elif rec[n][0] != lab:
                problems.append(f"{n}: Picks says {lab}, Record says {rec[n][0]}")
        for n in rec:
            if n not in seen:
                problems.append(f"{n} has a practice row on Record but isn't in the Picks list")
    elif "How this works" in _section(html, "picks"):
        problems.append("Picks has no practice list, but Record has practice rows")
    pk = _section(html, "picks")
    said = set()
    for m in re.finditer(r"<p class='warnline'><b>Can come back</b>: (.*?)</p>", pk, re.S):
        line = _clean(m.group(1))
        name = next((n for n in sorted(rec, key=len, reverse=True) if line.startswith(n + " ")), None)
        said.add(name)
        if name is None:
            problems.append("a Can come back line on Picks names a kind Record doesn't have")
            continue
        won = re.search(r"won [\d,]+ of [\d,]+", line)
        if rec[name][0] != "Can come back":
            problems.append(f"{name}: Picks says Can come back, Record says {rec[name][0]}")
        elif won and rec[name][1] and won.group(0) != rec[name][1]:
            problems.append(f"{name}: Picks says {won.group(0)}, Record says {rec[name][1]}")
    back = [n for n, (lab, _) in rec.items() if lab == "Can come back"]
    for n in back:
        if n not in said:
            problems.append(f"{n} reads Can come back on Record but Picks doesn't say so")
    refl = _section(html, "reflect")
    if refl and "Couldn't build this tab" not in refl and "Nothing to compare yet" not in refl:
        rw = page_text(refl)
        for n in back:
            if n not in rw:
                problems.append(f"{n} reads Can come back on Record but Reflect doesn't name it")
    return problems


def tab_lines(html):
    p = tab_problems(html)
    if not p:
        return ["Tab check: Picks, Reflect and Record agree on every practice kind"]
    return ["Tab check found problems, so this update isn't published:"] + [f"  {x}" for x in p]


def hold_if_disagree(html, out_dir):
    """Run the tab check on the page just built; write out_dir/HOLD when the tabs disagree (the
    publish step then leaves the last good page up), remove it when they agree. Log lines back."""
    import os
    hold = os.path.join(out_dir, HOLD_FILE)
    p = tab_problems(html)
    if p:
        with open(hold, "w") as f:
            f.write("tabs disagree\n")
    elif os.path.exists(hold):
        os.remove(hold)
    return tab_lines(html)
