from kweather.privacy import hide_my_bets


def test_hidden_on_github(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("SHOW_MY_BETS_IN_LOG", raising=False)
    assert hide_my_bets()


def test_shown_locally_or_when_asked(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert not hide_my_bets()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("SHOW_MY_BETS_IN_LOG", "1")
    assert not hide_my_bets()


def test_scorecard_leaves_out_real_bets(monkeypatch, tmp_path):
    from kweather.storage import DB
    from kweather.config import load_config
    from kweather.review import run_review
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("SHOW_MY_BETS_IN_LOG", raising=False)
    lines = []
    run_review(DB(str(tmp_path / "t.db")), load_config(), out=lines.append)
    text = "\n".join(lines)
    assert "Your real bets" not in text and "Your bets held" not in text
    assert "kept out of the run log" in text
