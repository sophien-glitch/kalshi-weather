"""TEMP probe: which weather markets Kalshi lists (public data only)."""
from collections import Counter
from .http import Http
from .sources.kalshi import KalshiClient


def run_probe(cfg, out):
    k = KalshiClient(Http("kalshi-weather-probe/1.0"), cfg["kalshi"]["base_urls"])
    ser = []
    for cat in ("Climate and Weather", "Weather", "Climate"):
        try:
            ser += k._get("/series", {"category": cat}).get("series") or []
        except Exception as e:
            out(f"PROBE wx series err {cat} {e}")
    seen = set()
    for s in ser:
        t = s.get("ticker")
        if t in seen:
            continue
        seen.add(t)
        out(f"PROBE wxs {t} | {s.get('frequency')} | {s.get('title')}")
    for t in sorted(seen):
        try:
            ms = k._paged_markets({"series_ticker": t, "status": "open"})
        except Exception as e:
            out(f"PROBE wxm {t} err {e}")
            continue
        if not ms:
            continue
        vol = sum(float(m.get("volume_fp") or m.get("volume") or 0) for m in ms)
        ev = Counter(m.get("event_ticker") for m in ms)
        m0 = ms[0]
        out(f"PROBE wxm {t} open={len(ms)} events={len(ev)} vol={vol:.0f} close={m0.get('close_time')} "
            f"title={m0.get('title')} | {m0.get('yes_sub_title')} | {(m0.get('rules_primary') or '')[:220]}")
