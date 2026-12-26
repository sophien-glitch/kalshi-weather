"""Dec 26 (her "Let's do all the things you suggest"): the page never calls practice pretend."""
import os
import tempfile
import unittest

from kweather.page_check import page_text, text_problems
from tests.test_bets import demo_setup


class NoPretend(unittest.TestCase):
    def test_page_has_no_pretend(self):
        from kweather.digest import write_digest
        with tempfile.TemporaryDirectory() as d:
            cfg, cities, db, kalshi = demo_setup(d)
            path = os.path.join(d, "index.html")
            write_digest(db, cfg, path)
            words = page_text(open(path).read())
            self.assertNotIn("pretend", words.lower())

    def test_check_catches_it(self):
        from datetime import date
        p = " | ".join(text_problems("<p>A pretend bet on every pick.</p>", date(2026, 12, 26), None, None))
        self.assertIn("says pretend", p)


if __name__ == "__main__":
    unittest.main()
