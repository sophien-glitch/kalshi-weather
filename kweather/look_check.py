"""Look check (Dec 20, her ask: "an automatic checker that does kind of the same UX review ... once a
week to make sure we haven't strayed and aren't building in a Frankenstein manner").

Runs on every update, after the page and words checks, and in the tests. It reads the built page
and lists what breaks the page's own design rules (her rules from Dec 7 to Dec 19 and the Laws of
UX review). The run log shows rule names and short phrases only, never her bets. The judgment
calls that a script can't make are in docs/look-checklist.md, which the weekly review reads.

Each rule has a short id, so a finding in the log says which rule it broke.
"""
import re

from .page_check import page_text

# Her rule (Dec 15 build): four text sizes on the whole page.
TEXT_SIZES = {12, 15, 18, 26}
# The tab and list names, written one way everywhere (Dec 7 redesign, Dec 17 labels).
NAMES = ("Bet now", "You have", "Skipped", "Game day", "My bets", "Reflect", "Record", "Practice only",
         "Still collecting", "Can come back", "On Bet now")
# Words she asked to keep off the page (jargon, short forms, betting slang).
JARGON = ("EV", "expected value", "Brier", "vig", "juice", "CLV", "closing line", "ROI", "API", "tier",
          "bucket", "n=", "stale", "pts", "reb", "ast", "asts", "yds", "contracts", "regress")
PRONOUNS = ("he", "she", "his", "him", "hers", "himself", "herself")
# Dec 21 (her "Do it", after the 5-line note she flagged above the unfilled orders): a note that
# introduces a list stays at about 2 phone lines. Longer explanations belong in short rows instead.
NOTE_MAX = 90
LIST_NOTE = re.compile(r"<p class='(?:sub|muted)'[^>]*>((?:(?!</p>|<p\b).)*)</p>\s*"
                       r"(?=<div class='card list'|<div class='list'|<table)", re.S)


def _visible(html):
    return page_text(html)


def _script_strings(html):
    """Text the page's scripts write into cards ('...' and "..." literals), for wording rules."""
    out = []
    for s in re.findall(r"<script\b[^>]*>(.*?)</script>", html or "", re.S | re.I):
        for t in re.findall(r"'((?:[^'\\\n]|\\.){4,})'", s):
            # sentences only: two or more words, no code
            if re.search(r"[A-Za-z]{2,} [A-Za-z]{2,}", t) and not re.search(r"[=;(){}]|\.forEach|\bvar\b", t):
                out.append(t)
    return out


TABS = {"picks": "Picks", "gameday": "Game day", "mine": "My bets", "reflect": "Reflect", "record": "Record"}


def _tab_at(html, i):
    """The tab a spot on the page sits on (from the section ids), for the log. Never page text."""
    m = None
    for m in re.finditer(r"<section id='([a-z]+)'", (html or "")[:i]):
        pass
    return TABS.get(m.group(1), "the page") if m else "the page"


def _sections(html):
    """(tab name, html) for each tab's section, and the rest of the page."""
    parts = re.split(r"(?=<section id='[a-z]+')", html or "")
    out = []
    for p in parts:
        m = re.match(r"<section id='([a-z]+)'", p)
        out.append((TABS.get(m.group(1), "the page") if m else "the page", p))
    return out


# Dec 20 (her "Fix both"): a bet or pick row that opens on tap (class brow or prow) is a row, not a
# fold, so a fold holding such rows is fine.
_ROW = re.compile(r"class='[^']*\b(?:brow|prow)\b")


def _nested_folds(html):
    """Where folds sit inside folds: a list of tab names, one per outer fold that holds another."""
    stack, where = [], []
    for m in re.finditer(r"<details\b[^>]*>|</details>", html or "", re.I):
        if m.group(0).startswith("</"):
            if stack:
                stack.pop()
            continue
        row = bool(_ROW.search(m.group(0)))
        stack.append(row)
        if not row and sum(1 for x in stack if not x) == 2:
            where.append(_tab_at(html, m.start()))
    return where


def problems(html):
    """[(rule id, plain finding)]; empty when the page keeps its own rules."""
    out = []
    words = _visible(html)
    js = _script_strings(html)

    sizes = {int(x) for x in re.findall(r"font-size:\s*(\d+)px", html or "")} - {0}
    for s in sorted(sizes - TEXT_SIZES):
        out.append(("sizes", f"a text size outside 12, 15, 18 and 26: {s}px"))

    for tab in dict.fromkeys(_nested_folds(html)):
        out.append(("folds", f"a fold sits inside another fold, on {tab}"))

    for name in NAMES:
        for variant in {name.title(), name.upper()} - {name}:
            if re.search(r"(?<![\w-])" + re.escape(variant) + r"(?![\w-])", words):
                out.append(("names", f"'{variant}' written another way than '{name}'"))

    for w in JARGON:
        pat = r"(?<![\w$])" + re.escape(w) + r"(?![\w])"
        flags = 0 if w.isupper() or w in ("n=",) else re.I
        hits = re.findall(pat, words, flags) + [x for s in js for x in re.findall(pat, s, flags)]
        if hits:
            out.append(("jargon", f"'{w}' on the page"))

    for p in PRONOUNS:
        if re.search(r"(?<![\w'])" + p + r"(?![\w'])", words, re.I):
            out.append(("pronouns", f"'{p}' on the page: use 'the player's' or the name"))

    prose = [words] + js
    if any(re.search(r"\w ?— ?\w", t) for t in prose):
        out.append(("dashes", "a long dash in a sentence"))
    if any("!" in re.sub(r"!==?|!\w|!\(", "", t) for t in [words]):
        out.append(("tone", "an exclamation mark"))

    for tab, chunk in _sections(html):
        for m in re.finditer(r"(?<![\d.,:/#\w-])(\d{4,})(?![\d:.,]\d|\w)", page_text(chunk)):
            if 2020 <= int(m.group(1)) <= 2030:
                continue
            # Dec 20: never echo the number; on the live page it can be a count of her bets.
            out.append(("numbers", f"a count of 1,000 or more without a comma, on {tab}"))
            break
    # Dec 27 (her yes to design fix 4): dollar amounts too, not only counts.
    for tab, chunk in _sections(html):
        if re.search(r"\$\d{4,}(?:\.\d\d)?(?!\d)", page_text(chunk)):
            out.append(("numbers", f"money of $1,000 or more without a comma, on {tab}"))
            break
    if re.search(r"(?<![\w])-\$\d", words) or re.search(r"\$-\d", words):
        out.append(("numbers", "money with a hyphen instead of a minus sign (−$)"))
    if re.search(r"\$\d+\.\d(?!\d)", words):
        out.append(("numbers", "money with one decimal place"))
    if re.search(r"\d\.\d{2,}¢", words):
        out.append(("numbers", "cents with more than one decimal place"))
    if re.search(r"\b\d+ ?c\b(?! share)", words) and re.search(r"\b\d+c\b", words):
        out.append(("numbers", "cents written as 'c' instead of '¢'"))

    for tab, chunk in _sections(html):
        for m in LIST_NOTE.finditer(chunk):
            if len(page_text(m.group(1)).strip()) > NOTE_MAX:
                out.append(("notes", f"a note over 2 lines above a list, on {tab}"))
                break

    for m in re.finditer(r"<summary[^>]*>(.*?)</summary>", html or "", re.S):
        t = re.sub(r"<[^>]+>", " ", m.group(1))
        if re.search(r"\b(more|older|all)\b\s*$", t.strip(), re.I) and re.search(r"\d", t):
            out.append(("lists", "a fold that may hide part of a list"))
    return _dedupe(out)


def _dedupe(xs):
    seen, out = set(), []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def lines(html):
    """For the run log: rule ids and fixed phrases only. A finding never quotes the page, which can
    hold her bets, except the rule's own word (like 'pts' or a text size)."""
    p = problems(html)
    if not p:
        return ["Look check: sizes, folds, names, words and numbers all follow the page's rules"]
    return [f"Look check found {len(p)}:"] + [f"  [{r}] {t}" for r, t in p]
