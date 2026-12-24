"""Product matching tests. Run: python -m unittest test_rules"""
import unittest

import crf_flow
import product_rules as rules


class Spellings(unittest.TestCase):
    def test_t_shirt(self):
        for text in ("MEN'S T-SHIRT", "MENS T SHIRT", "M TSHIRTS", "MT SHIRT"):
            self.assertEqual(rules.words(text), {"MENS", "T-SHIRT"}, text)

    def test_plural(self):
        self.assertEqual(rules.words("MEN'S PULLOVERS"), {"MENS", "PULLOVER"})


class HsCodes(unittest.TestCase):
    OPTIONS = ["6110202000 MEN'S PULLOVER", "6110303053 MEN'S PULLOVER"]

    def test_closest_code_wins(self):
        chosen, _ = crf_flow.match_product(self.OPTIONS, "6110303053", "MEN'S PULLOVER")
        self.assertEqual(chosen, self.OPTIONS[1])

    def test_warns_only_when_digits_differ(self):
        self.assertFalse(rules.code_differs("61103030", "6110303053"))
        self.assertTrue(rules.code_differs("61103010", "6110303053"))


if __name__ == "__main__":
    unittest.main()
