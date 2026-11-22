"""`python run.py check`: tests every live data source once and explains
what it found in plain words. Saves nothing. Run it first on a new computer."""
from datetime import timedelta

from .config import enabled_cities
from .pipeline import city_today, lst_midnight_utc
from .sources import noaa, nws, openmeteo
from .model import yes_range
from .sources.kalshi import KalshiClient, parse_market

OK, BAD, NOTE = "  OK  ", "  !!  ", "  ..  "


def run_check(cfg, http, now_utc, out=print):
    problems = 0
    k = KalshiClient(http, cfg["kalshi"]["base_urls"])
    for city in enabled_cities(cfg):
        out(f"\n{city['name']} ({city['series']}, station {city['station']})")
        today = city_today(city, now_utc)
        days = {today, today + timedelta(days=1)}

        # Kalshi
        try:
            raw = k.open_markets(city["series"])
            ms = [parse_market(m) for m in raw]
            mine = [m for m in ms if m["market_date"] in days]
            if not raw:
                problems += 1
                out(f"{BAD}Kalshi: no open markets in series {city['series']}. Check the series name on Kalshi.")
            else:
                out(f"{OK}Kalshi: {len(raw)} open ranges, {len(mine)} for today/tomorrow (via {k.working_base})")
                missing = [f for f in ("strike_type", "yes_ask", "yes_bid") if mine and mine[0][f] is None]
                if missing:
                    problems += 1
                    out(f"{BAD}Kalshi fields missing: {', '.join(missing)}. The field names may have changed.")
                for m in sorted(mine, key=lambda m: (m["market_date"], m["floor"] if m["floor"] is not None else -999))[:8]:
                    rng, note = yes_range(m)
                    out(f"{NOTE}{m['market_date']} {m['label']:<16} type={m['strike_type']} "
                        f"floor={m['floor']} cap={m['cap']} -> Yes if high in {rng}; "
                        f"Yes {m['yes_bid']}/{m['yes_ask']}, {m['yes_ask_size']} available")
                    if note:
                        problems += 1
                        out(f"{BAD}{note}")
                    elif rng is None:
                        problems += 1
                        out(f"{BAD}Can't tell which temperatures win '{m['label']}'; it will be skipped")
                rules = (ms[0]["rules_primary"] or "")
                names = [city["station_name"], city.get("rules_code") or ""]
                hit = next((n for n in names if n and n.lower() in rules.lower()), None)
                if hit:
                    out(f"{OK}Rules name {hit}, which matches config.yaml")
                else:
                    problems += 1
                    out(f"{BAD}Rules don't mention '{city['station_name']}'. Read them and fix the station:")
                    out(f"      {rules[:300]}")
        except Exception as e:
            problems += 1
            out(f"{BAD}Kalshi: {e}")

        # Open-Meteo
        for ens, cands in cfg["forecast"]["models"].items():
            try:
                name, raw = openmeteo.fetch_model(http, city["lat"], city["lon"], cands)
                series = list(openmeteo.member_series(raw))
                highs = {}
                for _, s in series:
                    for d, v in openmeteo.daily_highs(s, city["utc_offset_standard"]).items():
                        highs.setdefault(d, []).append(v)
                cover = ", ".join(f"{d}: {len(v)} highs, avg {sum(v) / len(v):.0f}°F"
                                  for d, v in sorted(highs.items()) if d in days)
                out(f"{OK}Forecast {ens}: model '{name}', {len(series)} members. {cover or 'no full days for today/tomorrow'}")
                if name != cands[0]:
                    out(f"{NOTE}  '{cands[0]}' didn't work; consider moving '{name}' to the front in config.yaml")
            except Exception as e:
                problems += 1
                out(f"{BAD}Forecast {ens}: none of {cands} worked ({e})")

        # NOAA's same-day forecasts (v2 anchor)
        an = cfg["forecast"].get("anchor") or {}
        if an.get("enabled", True):
            fetches = [(k.upper(), c, lambda c=c: noaa.fetch_point(http, city["lat"], city["lon"], c))
                       for k, c in (an.get("noaa_models") or noaa.MODELS).items()]
            fetches.append(("NWS hourly", ["forecastHourly"],
                            lambda: ("forecastHourly",) + noaa.nws_hourly(http, city["lat"], city["lon"])))
            for label, cands, fetch in fetches:
                try:
                    name, pairs, _ = fetch()
                    highs, ahead = noaa.highs_from_hourly(pairs, city["utc_offset_standard"], now_utc)
                    bits = []
                    for d in sorted(days):
                        if d in highs:
                            bits.append(f"{d}: high {highs[d]:.0f}°F")
                        elif d in ahead:
                            bits.append(f"{d}: warmest still to come {ahead[d]:.0f}°F")
                    out(f"{OK}{label}: '{name}', {len(pairs)} hours. {'; '.join(bits) or 'nothing for today/tomorrow'}")
                    if name != cands[0]:
                        out(f"{NOTE}  '{cands[0]}' didn't work; consider moving '{name}' to the front in config.yaml")
                except Exception as e:
                    problems += 1
                    out(f"{BAD}{label}: none of {cands} worked ({e})")

        # NWS
        try:
            highs, _ = nws.forecast_highs(http, city["lat"], city["lon"])
            txt = ", ".join(f"{d}: {h:.0f}°F" for d, h in sorted(highs.items()) if d in days)
            out(f"{OK}NWS forecast: {txt or 'no daytime highs for today/tomorrow'}")
        except Exception as e:
            problems += 1
            out(f"{BAD}NWS forecast: {e}")
        try:
            start = lst_midnight_utc(city, today).strftime("%Y-%m-%dT%H:%M:%SZ")
            obs, _ = nws.observations(http, city["station"], start)
            if obs:
                hi = max(v for _, v in obs)
                out(f"{OK}Live readings at {city['station']}: {len(obs)} today, highest so far {hi:.0f}°F")
            else:
                out(f"{NOTE}Live readings at {city['station']}: none yet today (normal just after midnight)")
        except Exception as e:
            problems += 1
            out(f"{BAD}Live readings: {e}")

    problems += _check_combos(k, out)
    _check_browser_access(cfg, out)

    out("")
    if problems:
        out(f"{problems} thing(s) need a look. Copy this output into Claude Code and ask it to fix them.")
    else:
        out("Everything answered. You're ready for: python run.py")
    return problems


def _check_combos(k, out):
    """Can the app see Kalshi's ready-made combos, and do they list their legs?"""
    out("\nCombos")
    try:
        evs = k.combo_events(limit=100, pages=1)
    except Exception as e:
        out(f"{BAD}Combos: {e}")
        return 1
    ms = [m for ev in evs for m in (ev.get("markets") or [])]
    status = {}
    for m in ms:
        status[m.get("status")] = status.get(m.get("status"), 0) + 1
    legs = sum(1 for m in ms if m.get("mve_selected_legs"))
    out(f"{OK if ms else NOTE}Combos: {len(evs)} events, {len(ms)} markets, statuses {status}, "
        f"{legs} list their legs")
    if evs:
        ev = evs[0]
        out(f"{NOTE}  first event keys: {sorted(ev.keys())[:20]}")
        if ms:
            out(f"{NOTE}  first market keys: {sorted(ms[0].keys())[:40]}")
    return 0


def _check_browser_access(cfg, out):
    """Can a web page read Kalshi's public prices straight from the browser?"""
    import urllib.request
    url = cfg["kalshi"]["base_urls"][0] + "/markets?limit=1"
    req = urllib.request.Request(url, headers={"Origin": "https://kalshi-weather.pages.dev",
                                               "User-Agent": "kalshi-weather-check"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            allow = r.headers.get("Access-Control-Allow-Origin")
            out(f"{NOTE}Browser access to Kalshi prices: status {r.status}, "
                f"Access-Control-Allow-Origin={allow!r}")
    except Exception as e:
        out(f"{NOTE}Browser access to Kalshi prices: {e}")
