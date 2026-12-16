"""Dec 16 (her "Yes remove"): the old "Go small or skip it" advice is off every card. The two
caution lines keep their facts and end cleanly."""
import inspect
import unittest

from kweather import digest


class NoGoSmall(unittest.TestCase):
    def test_gone_from_card_code(self):
        src = inspect.getsource(digest._pick_card).lower()
        self.assertNotIn("go small", src)
        self.assertIn("already leans its way.</div>", src)
        self.assertIn("the app is missing something.</div>", src)


if __name__ == "__main__":
    unittest.main()
