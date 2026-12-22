import unittest

import updater


class UpdaterTest(unittest.TestCase):
    def test_versoes(self):
        self.assertEqual(updater.parse_version("v1.6.0"), (1, 6, 0))
        self.assertTrue(updater.is_newer("v1.10.0", "1.9.9"))
        self.assertFalse(updater.is_newer("1.6.0", "1.6.0"))
        self.assertFalse(updater.is_newer("lixo", "1.6.0"))

    def test_repo(self):
        self.assertTrue(updater.valid_repo("usuario/repo"))
        self.assertFalse(updater.valid_repo("http://x"))
        with self.assertRaises(ValueError):
            updater.check("../x", "1.0")


if __name__ == "__main__":
    unittest.main()
