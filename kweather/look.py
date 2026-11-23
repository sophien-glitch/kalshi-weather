"""How a bet reads on the page: the league's icon, the teams' logos, the day,
and one plain sentence saying when the bet wins. Display only; nothing here
changes a pick or a price."""
import html
import re
from datetime import date

E = html.escape

LEAGUE_ICONS = {"NFL": "🏈", "College football": "🏈", "NBA": "🏀", "College basketball": "🏀",
                "Women's college basketball": "🏀", "NHL": "🏒", "MLB": "⚾", "Combo": "🔗"}
LEAGUE_SHORT = {"College football": "NCAA football", "College basketball": "NCAA basketball",
                "Women's college basketball": "NCAA women's basketball"}

# ESPN's logo files use their own team codes; these are the ones where Kalshi's differ.
ESPN_CODES = {
    "nba": {"GSW": "gs", "NOP": "no", "NYK": "ny", "SAS": "sa", "UTA": "utah", "WAS": "wsh"},
    "nfl": {"JAC": "jax", "LA": "lar", "WAS": "wsh"},
    "nhl": {"LA": "la", "NJD": "nj", "SJS": "sj", "TBL": "tb", "WAS": "wsh"},
}
LOGO_LEAGUE = {"NFL": "nfl", "NBA": "nba", "NHL": "nhl"}

STAT_VERBS = {"points": "scores", "rebounds": "gets", "assists": "gets", "threes": "makes",
              "passing yards": "throws for", "rushing yards": "runs for",
              "receiving yards": "catches for", "receptions": "makes"}

PROP_RE = re.compile(r"^(?P<player>.+?)(?: \((?P<team>[^)]+)\))? (?P<n>\d+)\+ (?P<stat>[a-z ]+?)"
                     r"(?:, (?P<rest>.*))?$")
GAME_RE = re.compile(r"^(?P<team>.+?) to beat (?P<opp>.+?)(?:, (?P<time>.*))?$")


def nice_day(dstr):
    """'2026-11-21' -> 'Sat, Nov 21'."""
    try:
        d = date.fromisoformat(dstr)
    except (TypeError, ValueError):
        return dstr or ""
    return f"{d.strftime('%a')}, {d.strftime('%b')} {d.day}"


def day_word(dstr, today):
    """'Today', 'Tomorrow' or '' for other days."""
    try:
        d = date.fromisoformat(dstr)
    except (TypeError, ValueError):
        return ""
    return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get((d - today).days, "")


def league_chip(category, league):
    if category == "weather":
        return "<span class='chip chip-wx'>🌡️ Daily high temp</span>"
    if category == "combo":
        return "<span class='chip'>🔗 Combo</span>"
    icon = LEAGUE_ICONS.get(league, "🎟️")
    name = LEAGUE_SHORT.get(league, league or "Sports")
    extra = " · player" if category == "props" else ""
    return f"<span class='chip'>{icon} {E(name)}{extra}</span>"


def game_codes(ticker):
    """KXNBAPTS-26NOV21MEMMIN-MEMTJEROME25-25 -> ('MEM', 'MIN'); also game tickers
    like KXNFLGAME-26NOV22NYGPHI-PHI. Returns (away, home) or (None, None)."""
    parts = (ticker or "").split("-")
    if len(parts) < 3 or len(parts[1]) < 11:
        return None, None
    teams, mine = parts[1][7:], parts[2]
    for k in (3, 2, 4):
        away, home = teams[:k], teams[k:]
        if 2 <= len(home) <= 4 and (mine.startswith(away) or mine.startswith(home)):
            return away, home
    return None, None


def _initials(name):
    words = [w for w in re.split(r"[\s.]+", name or "") if w]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def logo(league, code, name):
    """A team logo from ESPN for the pro leagues, falling back to the team's
    initials in a circle (always the case for college teams)."""
    badge = f"<span class='logo ini'>{E(_initials(name))}</span>"
    lg = LOGO_LEAGUE.get(league)
    if not (lg and code):
        return badge
    espn = ESPN_CODES[lg].get(code, code.lower())
    src = f"https://a.espncdn.com/i/teamlogos/{lg}/500/{E(espn)}.png"
    return (f"<span class='logo-wrap'><img class='logo' src='{src}' alt='{E(name or code)}' loading='lazy' "
            "referrerpolicy='no-referrer' onerror=\"this.parentNode.classList.add('nologo')\">"
            f"{badge}</span>")


def matchup_html(league, ticker, away, home):
    a, h = game_codes(ticker)
    return (f"<div class='matchup'>{logo(league, a, away)}<span>{E(away)}</span>"
            f"<span class='at'>at</span>{logo(league, h, home)}<span>{E(home)}</span></div>")


def describe(p, stations=None):
    """For one pick row: {'title', 'win', 'matchup' (html or ''), 'time'}.
    'win' is one sentence saying when the bet pays."""
    cat, side, label = p["category"], p["side"], p["label"] or ""
    out = {"title": label, "win": "", "matchup": "", "time": ""}
    if cat == "weather":
        city = p["city"]
        st = (stations or {}).get(city)
        where = f"{city} ({st})" if st else city
        day = nice_day(p["market_date"])
        out["title"] = f"{city}'s high: {label}"
        lead = f"You win if the highest temperature in {where} on {day}"
        above = re.match(r"^(\d+)° or above$", label)
        below = re.match(r"^(\d+)° or below$", label)
        pair = re.match(r"^(\d+)° to (\d+)°$", label)
        if side == "yes":
            out["win"] = f"{lead} is {label}."
        elif above:
            out["win"] = f"{lead} stays below {above[1]}°."
        elif below:
            out["win"] = f"{lead} is above {below[1]}°."
        elif pair:
            out["win"] = f"{lead} is anything except {pair[1]}° or {pair[2]}°."
        else:
            out["win"] = f"{lead} is anything except {label}."
        return out
    if cat == "sports":
        m = GAME_RE.match(label)
        if m:
            team, opp = m["team"], m["opp"]
            out["time"] = m["time"] or ""
            out["title"] = f"{team} to win"
            a, h = game_codes(p["ticker"])
            mine = (p["ticker"] or "").rsplit("-", 1)[-1]
            away, home = (team, opp) if a == mine else (opp, team)
            out["matchup"] = matchup_html(p["city"], p["ticker"], away, home)
            out["win"] = (f"You win if {team} beats {opp}." if side == "yes"
                          else f"You win if {team} does not beat {opp}.")
        return out
    if cat == "props":
        m = PROP_RE.match(label)
        if m:
            who, n, stat = m["player"], int(m["n"]), m["stat"]
            team = m["team"]
            rest = m["rest"] or ""
            bits = [b.strip() for b in rest.split(",")]
            if bits and bits[-1].endswith("ET"):
                out["time"] = bits.pop()
            game = ", ".join(bits)
            gm = re.match(r"^(?P<away>.+?) at (?P<home>.+)$", game)
            if gm:
                out["matchup"] = matchup_html(p["city"], p["ticker"], gm["away"], gm["home"])
            verb = STAT_VERBS.get(stat, "gets")
            out["title"] = f"{who}{f' ({team})' if team else ''}: {n}+ {stat}"
            out["win"] = (f"You win if {who} {verb} {n} or more {stat}." if side == "yes"
                          else f"You win if {who} ends with fewer than {n} {stat}.")
        return out
    if cat == "combo":
        out["title"] = f"Combo: {label}"
        out["win"] = ("You win only if every part of the combo happens." if side == "yes"
                      else "You win if at least one part of the combo doesn't happen.")
    return out
