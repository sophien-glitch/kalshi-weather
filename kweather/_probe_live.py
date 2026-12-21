"""TEMP probe (deleted after): encrypted with a one-time public key."""
import base64, contextlib, io, zlib

PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAvq6E2ptJEQwdQMMH0p86
tZmXWoDm1Dtb8Jc0HWFnEQsTsOz+rSKLXDoiZs8E4XWol/M6VgVeycXJEJAWBA70
RpZhjNc0AzB4C8i5HY0Obl4GlJfK/GTFUgCMX9lDGsQyoRYp7nugBera3JzpQjdn
kne7w3Ca25Vs/jmr0aWVn5KycYhSZrlXOM0D/ZiEgmjOWq6z8bIE3Kf+/4qOjc6/
IQ8be9wBbMZSU15IKrhjWs9cc1kvuUxQsmSyZgWEjpc7iDWkjCKq4o16UTv9fdvS
RsMHA5HdXVoOFtC6b/ifHVOOE2RJ/rwPjJbcqWUHXXXKEKRIafAwr+J75HFR4AiU
ZoQZUWDw6ftEH24wDkJLOVkZv83ohp2uMrNVDwZW2xe1oQJG1RpPcW0AwT1Rv9dj
PhEZBtkb0F4QLVBZ7FSse2JloE+MGNxwCjMnSUSZ8X/ti5dOsl5t8B+2Qa2LxuMU
jyImUX5sXqhPhDRVe9Tgj5IZHm75nKaILSt4yqgH3eqDAgMBAAE=
-----END PUBLIC KEY-----
"""


def _summary(db, cfg):
    import json, traceback
    out = []
    def P(*a):
        out.append(" ".join(str(x) for x in a))
    def fix(v):
        if isinstance(v, dict):
            return {str(k): fix(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [fix(x) for x in v]
        if hasattr(v, "keys") and not isinstance(v, str):
            try:
                return {k: fix(v[k]) for k in v.keys()}
            except Exception:
                return str(v)
        return v
    def J(v):
        try:
            return json.dumps(fix(v), default=str)[:6000]
        except Exception as ex:
            return "JERR " + str(ex)
    try:
        from .learning import kind_health, practice_summary
        from .digest import _kind_group
        kh = kind_health(db, cfg)
        ps = (practice_summary(db, cfg) or {}).get("groups") or {}
        for src, d in (("K", kh), ("G", ps)):
            for k, st in d.items():
                keep = {x: st.get(x) for x in ("name", "n", "won", "exp", "need", "pnl", "avg_cents", "days", "need_days",
                        "add7", "drop7", "next", "level", "span", "weekly", "live", "label", "first", "last")}
                P("KIND", src, _kind_group(st), J(keep))
    except Exception:
        P("KIND ERR", traceback.format_exc()[-700:])
    tests = []
    def add(name, fn):
        try:
            tests.append((name, fn()))
        except Exception:
            P("TEST ERR", name, traceback.format_exc()[-300:])
    from . import ingame as a, ingame_fav as b, ingame_half as c, college_form as d, reb_yes as e, threes_one as f
    from . import started_keep as g, close_line as h, home_away as i, closing as j
    add("ingame", lambda: a.stats(db)); add("ingame_fav", lambda: b.stats(db)); add("ingame_half", lambda: c.stats(db))
    add("college_form", lambda: d.practice_stats(db)); add("reb_yes", lambda: e.stats(db)); add("threes_one", lambda: f.stats(db))
    add("startk", lambda: g.stats(db)); add("closek", lambda: h.stats(db, cfg)); add("homeaway", lambda: i.stats(db))
    add("cut", lambda: j.cut_stats(db)); add("safer", lambda: j.safer_stats(db))
    from .waiting_practice import waiting_stats
    add("waitp", lambda: waiting_stats(db, 0.07))
    from .hourly_practice import hourly_stats, live_stats
    add("hourly_live", lambda: live_stats(db, cfg))
    from .wx_practice import stats as wx
    add("wxp", lambda: wx(db, cfg))
    from .new_sources import stats as ns
    add("newsrc", lambda: ns(db, cfg))
    from .kind_tests import stats as kt
    add("kindt", lambda: kt(db, cfg))
    from . import polymarket
    add("poly", lambda: polymarket.stats(db, cfg))
    for name, v in tests:
        P("TEST", name, J(v))
    try:
        P("HOURLY_LIVE_ROWS", J([dict(r) for r in db.q("SELECT series, side, price, yes_bid, yes_ask, mins_left, result FROM hourly_live")][:200]))
    except Exception:
        P("HL ERR", traceback.format_exc()[-300:])
    return "\n".join(out)


def run(db, cfg):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            t = _summary(db, cfg)
        except Exception:
            import traceback
            t = "ERR " + traceback.format_exc()
    data = zlib.compress(t.encode(), 9)
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    ct = Fernet(key).encrypt(data)
    pub = serialization.load_pem_public_key(PUB)
    ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    print("PROBEKEY " + base64.b64encode(ek).decode())
    s = ct.decode()
    for i in range(0, len(s), 3000):
        print("PROBECT %04d %s" % (i // 3000, s[i:i + 3000]))
