"""TEMP probe: are Kalshi's hourly temperature prices right? (public data only)"""
import time
from collections import defaultdict
from datetime import datetime
from .fees import fee_per_contract
from .http import Http
from .sources.kalshi import KalshiClient
from .waiting_practice import market_trades

SERIES = ["KXTEMPMIAH", "KXTEMPNYCHS", "KXTEMPCHIHS", "KXTEMPLAXHS", "KXTEMPNYCH", "KXTEMPCHIH",
          "KXTEMPAUSH", "KXTEMPBOSH", "KXTEMPDCH", "KXTEMPLAXH", "KXHIGHNYD"]
BANDS = [(0, .05), (.05, .15), (.15, .35), (.35, .65), (.65, .85), (.85, .95), (.95, 1.01)]


def _ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()


def _px(t):
    for k in ("yes_price_dollars", "yes_price"):
        v = t.get(k)
        if v is not None:
            v = float(v)
            return v / 100 if v > 1 else v
    return None


def run_probe(cfg, out):
    k = KalshiClient(Http("kalshi-weather-probe/1.0"), cfg["kalshi"]["base_urls"])
    since = int(time.time() - 5 * 86400)
    mk = []
    for s in SERIES:
        try:
            ms = k._paged_markets({"series_ticker": s, "status": "settled", "min_close_ts": since})
        except Exception as e:
            out(f"PROBE wxh {s} err {e}")
            continue
        ms = [m for m in ms if m.get("result") in ("yes", "no")]
        out(f"PROBE wxh {s} settled={len(ms)} events={len({m.get('event_ticker') for m in ms})}")
        mk += [(s, m) for m in ms]
    out(f"PROBE wxh total settled {len(mk)}")
    acc = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])
    done = 0
    for s, m in mk[:1800]:
        try:
            ct = _ts(m.get("close_time"))
            tr = market_trades(k, m["ticker"], ct - 4 * 3600, ct, pages=2)
        except Exception:
            continue
        done += 1
        y = m["result"] == "yes"
        tr = sorted((_ts(t.get("created_time")), _px(t)) for t in tr if t.get("created_time") and _px(t) is not None)
        for h in (60, 30, 10):
            prior = [p for ts, p in tr if ts <= ct - h * 60]
            if not prior:
                continue
            p = prior[-1]
            for lo, hi in BANDS:
                if lo <= p < hi:
                    a = acc[(h, f"{int(lo*100)}-{int(min(hi,1)*100)}")]
                    a[0] += 1
                    a[1] += y
                    a[2] += p
                    side_p, won = (p, y) if p >= 0.5 else (1 - p, not y)  # buy the favorite
                    cost = min(0.99, side_p + 0.01)
                    fee = fee_per_contract(cost, 10)
                    a[3] += (1 - cost - fee) if won else (-cost - fee)
                    a[4] += 1 if won else 0
    out(f"PROBE wxh traded markets checked {done}")
    for (h, b), a in sorted(acc.items(), key=lambda kv: (kv[0][0], int(kv[0][1].split('-')[0]))):
        out(f"PROBE wxh {h}min before, Yes price {b}c: n={a[0]} yes won={a[1]} price says {a[2]:.1f}; "
            f"buying the favorite 1c over: fav won {a[4]}, ${a[3]:+.2f} total ({a[3]/a[0]*100:+.1f}c each)")
