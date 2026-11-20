"""National Weather Service: the official forecast high and live station readings."""
from datetime import date

BASE = "https://api.weather.gov"
GEO = {"Accept": "application/geo+json"}


def c_to_f(c):
    return c * 9 / 5 + 32


def forecast_highs(http, lat, lon):
    """Returns ({date: official forecast high °F}, raw)."""
    point = http.get_json(f"{BASE}/points/{lat:.4f},{lon:.4f}", headers=GEO)
    url = (point.get("properties") or {}).get("forecast")
    if not url:
        return {}, point
    fc = http.get_json(url, headers=GEO)
    highs = {}
    for p in (fc.get("properties") or {}).get("periods") or []:
        if not p.get("isDaytime"):
            continue
        t = p.get("temperature")
        if isinstance(t, dict):
            t = t.get("value")
        if t is None:
            continue
        if p.get("temperatureUnit") == "C":
            t = c_to_f(t)
        d = date.fromisoformat(p["startTime"][:10])
        highs.setdefault(d, float(t))
    return highs, fc


def observations(http, station, start_utc_iso):
    """Station readings since start. Returns ([(iso_time, temp_f)], raw)."""
    raw = http.get_json(f"{BASE}/stations/{station}/observations",
                        params={"start": start_utc_iso}, headers=GEO)
    out = []
    for f in raw.get("features") or []:
        p = f.get("properties") or {}
        temp = p.get("temperature") or {}
        v = temp.get("value")
        if v is None:
            continue
        unit = temp.get("unitCode") or ""
        out.append((p.get("timestamp"), c_to_f(v) if "degC" in unit else float(v)))
    return out, raw
