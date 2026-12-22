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


class TestSemRelease(unittest.TestCase):
    def test_404_significa_sem_atualizacao(self):
        import io
        import urllib.error
        from unittest import mock
        err = urllib.error.HTTPError("u", 404, "nf", {}, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(updater.check(updater.DEFAULT_REPO, "1.6.0"), (None, None))
        self.assertTrue(updater.valid_repo(updater.DEFAULT_REPO))
