"""Temporary study: Kalshi's public prices (yes bid) at 7:32 PM ET Dec 15 for 14 game markets. Public data only."""
import json
import urllib.request
from datetime import datetime, timezone

T = ["KXNCAAWBGAME-26DEC15CINXAV-XAV", "KXNCAAMBGAME-26DEC15UTRGVDAY-DAY", "KXNCAAWBGAME-26DEC15COFCGASO-GASO",
     "KXNCAAWBGAME-26DEC15FAUUCF-UCF", "KXNCAAWBGAME-26DEC15UNCONEOM-UNCO", "KXNCAAMBGAME-26DEC15IONACHAR-CHAR",
     "KXNCAAWBGAME-26DEC15UICNIU-UIC", "KXNCAAWBGAME-26DEC15ARPBUAB-UAB", "KXNCAAWBGAME-26DEC15USTBGSU-BGSU",
     "KXNCAAWBGAME-26DEC15CCSUMAN-MAN", "KXNCAAWBGAME-26DEC15JVSTWICH-WICH", "KXNCAAMBGAME-26DEC15NKUETSU-ETSU",
     "KXNCAAMBGAME-26DEC15INSTUIC-UIC", "KXNCAAMBGAME-26DEC15NCSTUNC-NCST"]
B = "https://api.elections.kalshi.com/trade-api/v2"


def run(db, cfg, out):
    at = int(datetime(2026, 12, 16, 0, 32, tzinfo=timezone.utc).timestamp())
    for t in T:
        s = t.split("-")[0]
        url = f"{B}/series/{s}/markets/{t}/candlesticks?start_ts={at - 600}&end_ts={at + 60}&period_interval=1"
        try:
            req = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": "kalshi-weather study"})
            d = json.loads(urllib.request.urlopen(req, timeout=20).read())
            cs = d.get("candlesticks") or []
            last = cs[-1] if cs else None
            out("PX " + json.dumps({"t": t, "n": len(cs), "end": last and last.get("end_period_ts"),
                                    "yb": last and last.get("yes_bid"), "ya": last and last.get("yes_ask")})[:600])
        except Exception as e:
            out("PX " + json.dumps({"t": t, "err": str(e)[:200]}))
