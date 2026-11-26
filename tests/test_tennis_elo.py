import unittest
from datetime import datetime, timezone

from kweather import tennis_elo as te
from kweather.config import load_config
from kweather.digest import render_tennis_gaps
from kweather.storage import DB

PAGE = """<html><body><p>Last update: 2026-11-23</p><table id="reportable">
<tr><th>Elo Rank</th><th>Player</th><th>Age</th><th>Elo</th><th></th><th>hElo Rank</th><th>hElo</th>
<th>cElo Rank</th><th>cElo</th><th>gElo Rank</th><th>gElo</th><th>Peak Elo</th></tr>
<tr><td>1</td><td><a href="x">Jannik Sinner</a></td><td>25.2</td><td>2296.2</td><td></td><td>1</td>
<td>2280.0</td><td>2</td><td>2150.5</td><td>1</td><td>2200.0</td><td>2300</td></tr>
<tr><td>2</td><td><a href="y">Carlos Alcaraz</a></td><td>23.5</td><td>2250.0</td><td></td><td>2</td>
<td>2200.0</td><td>1</td><td>2290.0</td><td>2</td><td>2190.0</td><td>2260</td></tr>
<tr><td>3</td><td>Novak Djokovi&#263;</td><td>39.5</td><td>2100.0</td><td></td><td>3</td>
<td>2090.0</td><td>3</td><td>2050.0</td><td>3</td><td>2120.0</td><td>2400</td></tr>
</table></body></html>"""


class FakeHttp:
    def __init__(self):
        self.calls = 0

    def get_raw(self, url, params=None, headers=None):
        self.calls += 1
        return PAGE.encode()


class Up:
    def __init__(self):
        self.db = DB(":memory:")
        self.http = FakeHttp()
        self.now = datetime(2026, 11, 26, 15, tzinfo=timezone.utc)
        self.now_iso = self.now.isoformat(timespec="seconds")
        self.cfg = load_config()
        self.problems = []


def mk(t, label, ask, title="Sinner vs Alcaraz: ATP Finals"):
    return {"ticker": t, "label": label, "yes_ask": ask, "title": title, "rules_primary": ""}


class Ratings(unittest.TestCase):
    def test_parse_by_header(self):
        rows = te.parse_ratings(PAGE)
        self.assertEqual(rows[0], ("Jannik Sinner", 2296.2, 2280.0, 2150.5, 2200.0))
        self.assertEqual(rows[2][0], "Novak Djoković")
        self.assertEqual(te.parse_ratings("<html>nothing</html>"), [])

    def test_refresh_once_a_day_and_lookup(self):
        up = Up()
        self.assertEqual(te.refresh(up, ["atp"]), 3)
        self.assertEqual(te.refresh(up, ["atp"]), 0)
        self.assertEqual(up.http.calls, 1)
        self.assertAlmostEqual(te.rating(up.db, "atp", "Jannik Sinner", "hard"), (2296.2 + 2280.0) / 2)
        self.assertAlmostEqual(te.rating(up.db, "atp", "Carlos Alcaraz", "clay"), (2250 + 2290) / 2)
        self.assertIsNotNone(te.rating(up.db, "atp", "Novak Djokovic", "hard"))   # accents
        self.assertIsNone(te.rating(up.db, "atp", "Nobody Here", "hard"))

    def test_logs_big_gaps_only(self):
        up = Up()
        te.refresh(up, ["atp"])
        cfg = {"min_gap": 0.15, "stake": 10}
        # Ratings: Sinner ~0.60 on hard. Kalshi 40c on Sinner: a 20-point gap.
        n = te.check_gaps(up, "KXATPMATCH-26NOV26SINALC", [mk("A", "Jannik Sinner", 0.40),
                                                           mk("B", "Carlos Alcaraz", 0.62)], cfg, up.now_iso)
        self.assertEqual(n, 1)
        r = up.db.q("SELECT * FROM tennis_gaps")[0]
        self.assertEqual((r["player"], r["surface"]), ("Jannik Sinner", "hard"))
        # Priced close to the ratings: nothing.
        n = te.check_gaps(up, "KXATPMATCH-26NOV27SINALC", [mk("C", "Jannik Sinner", 0.55),
                                                           mk("D", "Carlos Alcaraz", 0.47)], cfg, up.now_iso)
        self.assertEqual(n, 0)
        html = render_tennis_gaps({"tennis_gaps": up.db.q("SELECT * FROM tennis_gaps")})
        self.assertIn("Tennis ratings check", html)
        self.assertIn("Jannik Sinner vs Carlos Alcaraz", html)

    def test_surface(self):
        self.assertEqual(te.surface_of("Roland Garros"), "clay")
        self.assertEqual(te.surface_of("Wimbledon 2027"), "grass")
        self.assertEqual(te.surface_of(None, "Australian Open"), "hard")


if __name__ == "__main__":
    unittest.main()
