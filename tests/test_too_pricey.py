from kweather.closing import practice_only, too_pricey

CFG = {"picks": {"practice_only": {"max_entry_cents": 93}}}


def row(price, fee=None, category="props", side="yes", ticker="KXNBAPTS-26DEC13HOUCHI-X-20"):
    return {"category": category, "side": side, "ticker": ticker, "price": price, "fee": fee,
            "reason": "", "created_at": "2026-12-13T20:00:00+00:00", "odds_at": None, "market_date": "2026-12-13"}


def test_price_plus_fee_at_cut_is_practice():
    assert too_pricey(row(0.92, 0.01), CFG["picks"]["practice_only"])
    assert practice_only(row(0.92, 0.01), CFG)


def test_under_cut_stays():
    assert not too_pricey(row(0.90, 0.01), CFG["picks"]["practice_only"])


def test_no_fee_uses_one_share_taker_fee():
    # 92c on 1 share: 0.07 x .92 x .08 = 0.52c, rounded up to 1c -> 93c
    assert too_pricey(row(0.92, None), CFG["picks"]["practice_only"])
    assert not too_pricey(row(0.91, 0.0), CFG["picks"]["practice_only"])


def test_games_count_weather_does_not():
    assert practice_only(row(0.95, 0.01, category="sports", ticker="KXNBAGAME-26DEC13HOUCHI-CHI"), CFG)
    assert not too_pricey(row(0.95, 0.01, category="weather"), {}) 
    assert not practice_only(row(0.95, 0.01, category="weather", ticker="KXHIGHNY-26DEC13-T40"), CFG)


def test_off_without_setting():
    assert not practice_only(row(0.97, 0.01), {"picks": {"practice_only": {}}})
