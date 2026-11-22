"""The NBA's official injury report (official.nba.com), read from its PDF.

Teams must file it before every game; the league posts a new PDF every 15
minutes on game days, and the season page links each one. The app reads the
newest. Statuses: Out, Doubtful, Questionable, Probable, Available.

Needs the small `pypdf` package (in requirements.txt). If the page or PDF
can't be read, the app falls back to ESPN's injury list.
"""
import io
import re
from datetime import datetime

from .sgo import norm_name

STATUSES = ("Out", "Doubtful", "Questionable", "Probable", "Available")
LINK = re.compile(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})(?:_(\d{2}))?(AM|PM)\.pdf")
SUFFIX = {"jr.", "jr", "sr.", "sr", "ii", "iii", "iv"}
# Team names sit between rows of the report; a reason stops where one starts.
TEAMS = ("Atlanta Hawks", "Boston Celtics", "Brooklyn Nets", "Charlotte Hornets", "Chicago Bulls",
         "Cleveland Cavaliers", "Dallas Mavericks", "Denver Nuggets", "Detroit Pistons", "Golden State Warriors",
         "Houston Rockets", "Indiana Pacers", "LA Clippers", "Los Angeles Lakers", "Memphis Grizzlies",
         "Miami Heat", "Milwaukee Bucks", "Minnesota Timberwolves", "New Orleans Pelicans", "New York Knicks",
         "Oklahoma City Thunder", "Orlando Magic", "Philadelphia 76ers", "Phoenix Suns", "Portland Trail Blazers",
         "Sacramento Kings", "San Antonio Spurs", "Toronto Raptors", "Utah Jazz", "Washington Wizards")
PARTICLES = {"de", "De", "da", "Da", "van", "Van", "di", "Di", "le", "Le", "del", "Del"}


def season_pages(now_et):
    y = now_et.year if now_et.month >= 8 else now_et.year - 1
    s = f"{y}-{(y + 1) % 100:02d}"
    return [f"https://official.nba.com/nba-injury-report-{s}-season/",
            f"https://official.nba.com/nba-injury-report-{s}/"]


def newest_link(html):
    """The newest report linked on the season page, as (url, time it was posted ET)."""
    best = None
    for m in LINK.finditer(html or ""):
        day, hh, mm, ap = m.groups()
        try:
            t = datetime.strptime(f"{day} {hh}:{mm or '00'} {ap}", "%Y-%m-%d %I:%M %p")
        except ValueError:
            continue
        if best is None or t > best[1]:
            best = (m.group(0), t)
    return best


def pdf_text(data):
    from pypdf import PdfReader
    rd = PdfReader(io.BytesIO(data))
    return " ".join(" ".join((p.extract_text() or "").split()) for p in rd.pages)


def parse(text):
    """{norm name: {"player": 'First Last', "status": ..., "reason": ...}} from the
    report's text. Each row reads 'Last, First Status Reason'; team names and game
    details sit between rows and are skipped."""
    t = re.sub(r"Injury Report: \S+ \S+ [AP]M Page \d+ of \d+", " ", text or "")
    t = re.sub(r"(\w)- (\w)", r"\1-\2", t)  # words split across lines: 'Karl- Anthony'
    toks = t.split()
    out = {}
    stat = set(STATUSES)
    for i, tok in enumerate(toks):
        if tok not in stat or i < 2:
            continue
        # Walk back to the token that ends with a comma: that's the last name.
        j = i - 1
        while j > 0 and not toks[j].endswith(",") and i - j <= 4:
            j -= 1
        if not toks[j].endswith(","):
            continue
        first = " ".join(toks[j + 1:i])
        last = [toks[j].rstrip(",")]
        k = j - 1
        if last[0].lower() in SUFFIX and k >= 0:  # 'Clayton Jr., Walter'
            last.insert(0, toks[k])
            k -= 1
        if k >= 0 and toks[k] in PARTICLES:
            last.insert(0, toks[k])  # 'de Larrea, Sergio'
        if not first or not first[0].isalpha():
            continue
        name = f"{first} {' '.join(last)}"
        reason = []
        for w in toks[i + 1:i + 14]:
            if w.endswith(","):
                # The next player's name: drop words of it already collected ('Lively II,', 'de Larrea,').
                if reason and w.rstrip(",").lower() in SUFFIX:
                    reason.pop()
                if reason and reason[-1] in PARTICLES:
                    reason.pop()
                break
            if w in stat or w == "NOT" or re.match(r"\d\d:\d\d|\d+/\d+/\d{4}", w):
                break
            reason.append(w)
        why = " ".join(reason).replace("Injury/Illness - ", "")
        for team in TEAMS:
            why = why.split(team)[0]
        out[norm_name(name)] = {"player": name, "status": tok, "reason": " ".join(why.split()[:5])}
    return out


def fetch(http, now_et):
    """Newest report: (rows, posted_at ET datetime, url). Raises if none can be read."""
    last = None
    for page in season_pages(now_et):
        try:
            html = http.get_raw(page).decode("utf-8", "replace")
        except Exception as e:
            last = e
            continue
        found = newest_link(html)
        if not found:
            continue
        url, posted = found
        return parse(pdf_text(http.get_raw(url))), posted, url
    raise last or RuntimeError("no report linked on the NBA's injury page")
