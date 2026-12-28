"""Phone alert for new Bet now picks (Dec 18, her yes).

Each update, after the page is written, `queue` finds the picks on Bet now that she hasn't been
told about yet: regular, thin-day and likely picks that aren't practice only, that she doesn't
hold, and whose game hasn't started, and saves them to data/pending_alerts.json. After the page is
published, `send` posts one message to the free ntfy app, to the private topic name in the
repository secret NTFY_TOPIC, so a tap opens a page that already shows them. Only once ntfy accepts
the message are the picks marked told in the database (so each pick alerts once); with no
NTFY_TOPIC, or if the send fails, nothing is marked and the next update tries again (Dec 18 fix:
the first version marked picks before sending, so one alert made before her topic existed was lost).

The log never shows a count, the topic or her account data (which picks she holds decides
what's new, so even the count stays out of the public log). Read-only: an
alert tells her about a pick; nothing is ordered.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
    EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    from datetime import timedelta
    EASTERN = timezone(timedelta(hours=-5))

SCHEMA = "CREATE TABLE IF NOT EXISTS alert_sent (ticker TEXT, side TEXT, sent_at TEXT, PRIMARY KEY (ticker, side))"
# Marks made before her ntfy topic existed (Dec 18, before 4:20 AM UTC) were never sent; the
# first queue after the fix clears them so those picks can still alert while they're on Bet now.
NEVER_SENT_BEFORE = "2026-12-18T04:20:00"
CARDS = ("pick", "small", "likely")
PAGE = "https://kalshi-weather.pages.dev/"


def _line(c, now_ms):
    n = int(c.get("n_now") or 1)
    s = (f"Buy {str(c['side']).capitalize()} · {c.get('title') or c.get('tk')} · "
         f"{n} share{'' if n == 1 else 's'}, "
         + (f"Max price {c.get('limit')}¢" if c.get("maxp") else f"pay up to {c.get('limit')}¢"))
    until = c.get("until") or 0
    if until and until > now_ms:
        at = datetime.fromtimestamp(until / 1000, timezone.utc).astimezone(EASTERN)
        s += f" · place after {at.strftime('%I:%M %p').lstrip('0')}"
    return s


def queue(db, g, path, now=None):
    """Saves this update's Bet now picks she hasn't been told about to `path` (nothing is marked
    told until `send` gets ntfy's OK). Returns the count."""
    now = now or datetime.now(timezone.utc)
    now_ms = now.timestamp() * 1000
    db.x(SCHEMA)
    db.x("DELETE FROM alert_sent WHERE sent_at < ?", (NEVER_SENT_BEFORE,))
    db.commit()
    told = {(r["ticker"], r["side"]) for r in db.q("SELECT ticker, side FROM alert_sent")}
    new, seen = [], set()
    for c in ((g or {}).get("_audit") or {}).get("cards") or []:
        key = (c.get("tk"), c.get("side"))
        if (c.get("pane") != "now" or c.get("card") not in CARDS or c.get("practice") or c.get("held")
                or not key[0] or key in told or key in seen):
            continue
        if c.get("start") and c["start"] <= now_ms:
            continue
        seen.add(key)
        new.append(c)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump({"lines": [_line(c, now_ms) for c in new], "keys": [[c["tk"], c["side"]] for c in new]}, f)
    return len(new)


def _mark_told(db, keys, now):
    db.x(SCHEMA)
    stamp = now.isoformat(timespec="seconds")
    for tk, side in keys:
        db.x("INSERT OR IGNORE INTO alert_sent (ticker, side, sent_at) VALUES (?,?,?)", (tk, side, stamp))
    db.commit()


def message(lines):
    """(title, body) for one ntfy message."""
    n = len(lines)
    title = f"{n} new Bet now pick{'' if n == 1 else 's'}"
    shown = lines[:8]
    body = "\n".join(shown) + (f"\n...and {n - len(shown)} more on the page" if n > len(shown) else "")
    return title, body


def send(path, topic=None, post=None, db=None, now=None):
    """Posts the saved picks to ntfy, then marks them told in `db` once ntfy accepts the message.
    Returns the run-log line (no count, never the topic)."""
    topic = topic if topic is not None else os.environ.get("NTFY_TOPIC", "")
    try:
        with open(path) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    lines, keys = saved.get("lines") or [], saved.get("keys") or []
    if os.path.exists(path):
        os.remove(path)
    if not lines:
        return "Bet now alerts: nothing new"
    if not topic.strip():
        return "Bet now alerts: off (no NTFY_TOPIC secret yet)"
    title, body = message(lines)
    try:
        status = (post or _post)(topic.strip(), title, body)
    except Exception as e:
        return f"Bet now alerts: not sent ({type(e).__name__}), will try again next update"
    if not 200 <= int(status) < 300:
        return f"Bet now alerts: ntfy answered {status}, will try again next update"
    if db is not None:
        _mark_told(db, keys, now or datetime.now(timezone.utc))
    return "Bet now alerts: sent"


def test(topic=None, post=None):
    """One test message, so she knows the alert reaches her phone. Returns the run-log line."""
    topic = topic if topic is not None else os.environ.get("NTFY_TOPIC", "")
    if not topic.strip():
        return "Test alert: not sent (no NTFY_TOPIC secret found)"
    try:
        status = (post or _post)(topic.strip(), "Edge Piece alerts are working",
                                 "This is a test. Each new Bet now pick will show up here once, right after the page "
                                 "updates. Tap to open the page.")
    except Exception as e:
        return f"Test alert: not sent ({type(e).__name__})"
    return "Test alert: sent" if 200 <= int(status) < 300 else f"Test alert: ntfy answered {status}"


def _post(topic, title, body):
    req = urllib.request.Request(f"https://ntfy.sh/{urllib.parse.quote(topic, safe='')}", data=body.encode("utf-8"),
                                 method="POST", headers={"Title": title, "Click": PAGE, "Tags": "moneybag"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status
