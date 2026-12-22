import unittest

import credits


class CreditsTest(unittest.TestCase):
    def test_texto_do_rodape(self):
        t = credits.footer_text()
        self.assertIn("Paulo Sérgio dos Santos Fontes", t)
        self.assertIn("(79) 98805-6632", t)
        self.assertIn("79988056632", t)


if __name__ == "__main__":
    unittest.main()
