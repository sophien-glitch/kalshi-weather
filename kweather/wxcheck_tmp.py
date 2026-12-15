"""Temporary live check of wx_practice's readers (branch only, public data only)."""
from datetime import datetime, timedelta, timezone


def run_check(db, cfg, out=print):
    from .http import Http
    from .sources.kalshi import KalshiClient
    from . import wx_practice as wx
    from .config import user_agent
    out("##### WXCHECK #####")
    http = Http(user_agent(cfg))
    now = datetime.now(timezone.utc)
    k = KalshiClient(http, cfg["kalshi"]["base_urls"])

    class Up:
        pass
    up = Up()
    up.db, up.cfg, up.http, up.kalshi, up.now, up.now_iso = db, cfg, http, k, now, now.isoformat()
    wx.setup(db)
    for ser in ("KXHIGHTPHX", "KXHIGHTDAL"):
        try:
            sr = k.series(ser)
            out(f"  {ser} sources {sr.get('settlement_sources')}")
            ms = k.open_markets(ser)[:1]
            out(f"  {ser} rules {(ms[0].get('rules_primary') if ms else '')[:300]}")
        except Exception as e:
            out(f"  {ser} failed {str(e)[:200]}")
    d = now.strftime("%Y%m%d")
    for hh in ("01", "07"):
        u = f"{wx.NBM_ROOT}/blend.{d}/{hh}/text/blend_nbptx.t{hh}z"
        try:
            r = http.session.get(u, timeout=60, stream=True, headers={"Accept": "*/*"})
            out(f"  {hh}z status {r.status_code}")
            r.close()
        except Exception as e:
            out(f"  {hh}z failed {str(e)[:150]}")
    for c in wx.settings(cfg).get("extra_cities") or []:
        out(f"  {c['series']} station: {wx.series_station(up, c['series'])}")
    cities = wx._cities(up)
    out("  cities: " + ", ".join(f"{c[0]}/{c[2]}/{c[4]}" for c in cities))
    blocks, url = wx.read_nbp(http.session, [c[2] for c in cities], now)
    out(f"  bulletin: {url} stations {sorted(blocks)}")
    for name, series, st, off, slug in cities:
        day = (now + timedelta(hours=off)).date()
        nb = wx.parse_nbp_block(blocks.get(st), day)
        nb2 = wx.parse_nbp_block(blocks.get(st), day + timedelta(days=1))
        pp = wx.poly_prices(http, slug, day + timedelta(days=1), 0.1) if slug else {}
        out(f"  {name} {day}: nbm {nb and (nb['mean'], nb['sd'])} next day {nb2 and (nb2['mean'], nb2['sd'])}"
            f" | polymarket next day {len(pp)} brackets {sorted(pp.items(), key=lambda kv: str(kv[0]))[:3]}")
    out("##### END WXCHECK #####")
