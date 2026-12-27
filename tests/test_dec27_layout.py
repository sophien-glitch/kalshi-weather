"""Dec 27 (audit fix 5): the two-bar grid rule hit My bets' rows too, so in Chrome names broke one
letter a line. It now applies only to the bar rows."""
import re
import unittest

from kweather import digest


class Layout(unittest.TestCase):
    def test_grid_only_on_bar_rows(self):
        css = open(digest.__file__).read()
        self.assertIn("span.brow{display:grid", css)
        self.assertIsNone(re.search(r"(?<![\w.])\.brow\{display:grid", css))


if __name__ == "__main__":
    unittest.main()
