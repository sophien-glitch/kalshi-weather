"""Temporary study (Dec 13): why each flagged pick is or isn't on Bet now. Prints no account data."""


def run_study(db, cfg, out):
    from . import digest, closing
    g = digest.gather(db, cfg)
    po = (cfg.get("picks") or {}).get("practice_only") or {}
    print("=== STUDY betnow ===")
    for kind, lst in (("pick", g.get("picks") or []), ("likely", g.get("likely") or [])):
        for p in lst:
            why = []
            if closing.coin_flip(p, cfg): why.append("coin_flip")
            if p["category"] in ("props", "sports") and closing.too_pricey(p, po): why.append("93c+")
            if p["category"] == "props":
                if closing.stale_odds(p, po): why.append("stale_odds")
                if closing.before_game_day(p, po): why.append("before_game_day")
                if closing.form_against(p, po): why.append("form_against")
            if closing.practice_only(p, cfg) and not why: why.append("practice_other(no_series/morning)")
            if digest.is_hidden(p, cfg): why.append("hidden_kind")
            print(f"  {kind:6} {digest.is_smaller(p) and 'small' or ''} {p['ticker']} {p['side']} "
                  f"{p['prob']:.2f}@{p['price']:.2f} -> {','.join(why) or 'SHOWN (Bet now or You have)'}")
    print("=== END STUDY ===")
