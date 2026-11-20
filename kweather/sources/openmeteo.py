"""Open-Meteo ensemble forecasts: one forecast high per ensemble member.

Free for personal, non-commercial use, no key. Each ensemble (GFS, ECMWF,
ICON) is asked for separately so its members never get mixed up, and the
daily high is taken from hourly values for the climate-report day
(local standard time), which is what Kalshi settles on.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from ..http import HttpError

URL = "https://ensemble-api.open-meteo.com/v1/ensemble"


def member_series(raw):
    """Yields (member_name, [(unix_time, temp_f), ...]) for every member.
    Keys look like temperature_2m (control run) and temperature_2m_member01;
    anything starting with temperature_2m counts, whatever suffix it carries."""
    hourly = (raw or {}).get("hourly") or {}
    times = hourly.get("time") or []
    for key, values in hourly.items():
        if not key.startswith("temperature_2m") or not isinstance(values, list):
            continue
        name = key[len("temperature_2m"):].lstrip("_") or "control"
        yield name, list(zip(times, values))


def daily_highs(series, utc_offset_hours, min_hours=20):
    """Max temperature per climate day (local standard time). Days with fewer
    than min_hours of values are dropped so a half day never counts as a high."""
    tz = timezone(timedelta(hours=utc_offset_hours))
    by_day = defaultdict(list)
    for t, v in series:
        if v is None:
            continue
        if isinstance(t, (int, float)):
            dt = datetime.fromtimestamp(t, tz)
        else:  # ISO string in GMT
            dt = datetime.fromisoformat(str(t)).replace(tzinfo=timezone.utc).astimezone(tz)
        by_day[dt.date()].append(float(v))
    return {d: max(vals) for d, vals in by_day.items() if len(vals) >= min_hours}


def fetch_model(http, lat, lon, candidates):
    """Tries each model name until one returns members. Returns
    (name_used, raw_json). Raises HttpError if none work."""
    errors = []
    for name in candidates:
        params = {
            "latitude": lat, "longitude": lon, "hourly": "temperature_2m",
            "models": name, "temperature_unit": "fahrenheit", "timezone": "GMT",
            "timeformat": "unixtime", "forecast_days": 3, "past_days": 1,
        }
        try:
            raw = http.get_json(URL, params=params)
        except HttpError as e:
            errors.append(f"{name}: {e.status or ''} {e.detail[:120]}".strip())
            continue
        if sum(1 for _ in member_series(raw)) > 1:
            return name, raw
        errors.append(f"{name}: no ensemble members in the response")
    raise HttpError(URL, None, "; ".join(errors))
