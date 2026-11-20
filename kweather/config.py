"""Loads config.yaml and fills in defaults."""
import os

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    "contact_email": "",
    "keep_raw_days": 30,
    "kalshi": {"base_urls": ["https://api.elections.kalshi.com/trade-api/v2"]},
    "forecast": {
        "models": {"gfs": ["gfs025"]},
        "member_spread_f": 1.5,
        "max_forecast_age_hours": 6,
        "obs_floor_margin_f": 1,
    },
    "picks": {
        "min_ev_cents": 5,
        "min_contracts_available": 20,
        "min_price_cents": 3,
        "max_price_cents": 97,
        "paper_stake": 10,
        "fee_rate": 0.07,
        "near_misses_to_show": 4,
    },
    "email": {"enabled": False},
    "sports": {"enabled": False, "odds_key_env": "ODDS_API_KEY", "odds_regions": "us",
               "odds_every_hours": 4, "lookahead_hours": 48, "min_books": 3, "min_ev_cents": 4,
               "leagues": []},
    "props": {"enabled": False, "odds_key_env": "SPORTSGAMEODDS_API_KEY", "odds_every_hours": 8,
              "lookahead_hours": 30, "min_books": 2, "min_ev_cents": 5, "leagues": []},
    "combos": {"enabled": False, "scan": True, "scan_events": 200, "max_leg_spread_cents": 6,
               "min_ev_cents": 5, "log_top": 15},
    "bets": {"file": "bets.csv", "edit_url": "", "account_days": 120, "kalshi_export": {"file": ""}},
}


def _merge(base, extra):
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path=None):
    path = path or os.path.join(ROOT, "config.yaml")
    with open(path) as f:
        raw = yaml.safe_load(f) or {}
    cfg = _merge(DEFAULTS, raw)
    for c in cfg.get("cities", []):
        c.setdefault("enabled", True)
        c.setdefault("bias_f", 0)
    return cfg


def enabled_cities(cfg):
    return [c for c in cfg.get("cities", []) if c.get("enabled")]


def user_agent(cfg):
    contact = (cfg.get("contact_email") or "").strip()
    ua = "kalshi-weather-personal/0.1"
    return f"{ua} ({contact})" if contact else ua
