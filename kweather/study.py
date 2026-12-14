def run_study(db, cfg, now):
    from .learning import kind_health
    from . import combo_log
    h = kind_health(db, cfg)
    for k, st in sorted(h.items(), key=lambda kv: -kv[1]["n"]):
        print(f"STUDY {st['name']}: n {st['n']} won {st['won']} {st['avg_cents']:+.1f}c z {st['z']:+.2f} behind {st['behind']}")
    print("STUDY combos", combo_log.stats(db))
