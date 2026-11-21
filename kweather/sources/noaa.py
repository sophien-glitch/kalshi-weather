"""NOAA's own short-range forecasts, the ones people who bet these markets
lean on: the National Blend of Models (NBM) and the HRRR, read through
Open-Meteo's free forecast API (no key), plus the NWS hourly forecast.

Each gives a forecast high for the climate day (local standard time), and,
for today, the warmest temperature it still expects for the rest of the day.
"""
from datetime import datetime, timedelta, timezone

from ..http import HttpError

URL = "https://api.open-meteo.com/v1/forecast"
NWS = "https://api.weather.gov"
GEO = {"Accept": "application/geo+json"}

# Names to try in order; Open-Meteo has renamed models before.
MODELS = {"nbm": ["ncep_nbm_conus", "nbm_conus"], "hrrr": ["ncep_hrrr_conus", "gfs_hrrr"]}


def _local(t, offset):
    tz = timezone(timedelta(hours=offset))
    if isinstance(t, (int, float)):
        return datetime.fromtimestamp(t, tz)
    return datetime.fromisoformat(str(t).replace("Z", "+00:00")).astimezone(tz)


def highs_from_hourly(pairs, offset, now_utc, min_hours=20):
    """pairs: [(time, temp_f)]. Returns ({date: high}, {date: max still to come})."""
    by_day, ahead = {}, {}
    count = {}
    now_local = now_utc.astimezone(timezone(timedelta(hours=offset)))
    for t, v in pairs:
        if v is None:
            continue
        dt = _local(t, offset)
        d = dt.date()
        by_day[d] = max(by_day.get(d, -999.0), float(v))
        count[d] = count.get(d, 0) + 1
        if dt >= now_local - timedelta(minutes=30):
            ahead[d] = max(ahead.get(d, -999.0), float(v))
    highs = {d: h for d, h in by_day.items() if count[d] >= min_hours}
    return highs, ahead


def fetch_point(http, lat, lon, candidates):
    """Returns (model_name, [(unix_time, temp_f)]) from the first name that works."""
    errors = []
    for name in candidates:
        params = {"latitude": lat, "longitude": lon, "hourly": "temperature_2m", "models": name,
                  "temperature_unit": "fahrenheit", "timezone": "GMT", "timeformat": "unixtime",
                  "forecast_days": 3, "past_days": 1}
        try:
            raw = http.get_json(URL, params=params)
        except HttpError as e:
            errors.append(f"{name}: {e.status or ''} {e.detail[:100]}".strip())
            continue
        h = (raw or {}).get("hourly") or {}
        key = next((k for k in h if k.startswith("temperature_2m")), None)
        vals = h.get(key) or []
        if any(v is not None for v in vals):
            return name, list(zip(h.get("time") or [], vals)), raw
        errors.append(f"{name}: no temperatures in the response")
    raise HttpError(URL, None, "; ".join(errors))


def nws_hourly(http, lat, lon):
    """The NWS hourly forecast: [(iso_start, temp_f)], raw."""
    point = http.get_json(f"{NWS}/points/{lat:.4f},{lon:.4f}", headers=GEO)
    url = (point.get("properties") or {}).get("forecastHourly")
    if not url:
        return [], point
    fc = http.get_json(url, headers=GEO)
    out = []
    for p in (fc.get("properties") or {}).get("periods") or []:
        t = p.get("temperature")
        if isinstance(t, dict):
            t = t.get("value")
        if t is None:
            continue
        if p.get("temperatureUnit") == "C":
            t = t * 9 / 5 + 32
        out.append((p.get("startTime"), float(t)))
    return out, fc
