"""Dec 26 (her "Yes obviously build it"): with more than 8 picks, the "more passed" note came first
among the day's Bet now parts and holds no cards, so the page hid the whole day while the button
said 10. The page script must look for cards in every Bet now part of the day."""
import re
import unittest

from kweather import digest


class EmptyBetNow(unittest.TestCase):
    def test_script_looks_in_every_part(self):
        js = digest.SEG_JS
        self.assertIn("""d.querySelector('[data-pane="'+g+':'+v+'"] [data-live]:not([hidden])')""", js)
        # The Dec 25 way took the first part only, which can be the note.
        self.assertNotRegex(js, r"box=d\.querySelector\('\[data-pane=")

    def test_note_still_marked_as_bet_now(self):
        """The note keeps its Bet now mark, so it hides on You have and Skipped; that's only safe now."""
        src = open(digest.__file__).read()
        self.assertTrue(re.search(r"class='sub morenote' data-pane='picks:now'", src))


if __name__ == "__main__":
    unittest.main()
