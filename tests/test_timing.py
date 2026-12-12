from kweather.pipeline import Updater


def test_tick_prints_each_part_as_it_finishes(capsys):
    up = Updater.__new__(Updater)
    up.tick("start")
    assert capsys.readouterr().out == ""
    up.tick("Player props")
    out = capsys.readouterr().out
    assert out.startswith("[time] Player props: ") and "(total " in out
