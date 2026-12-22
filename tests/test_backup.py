import tempfile
import unittest

import backup
from modem import parse_forms

HTML = """<form action="x" method="post">
<input type="text" name="ssid" value="Casa">
<input type="password" name="wpakey" value="segredo123">
<input type="checkbox" name="en" value="1" checked>
<input type="checkbox" name="hid" value="1">
<input type="radio" name="mode" value="a"><input type="radio" name="mode" value="b" checked>
</form>"""


class BackupTest(unittest.TestCase):
    def test_snapshot(self):
        snap = backup.snapshot_form(parse_forms(HTML)[0])
        self.assertEqual(snap, {"ssid": "Casa", "wpakey": "***", "en": True,
                                "hid": False, "mode": "b"})

    def test_write_sem_senha(self):
        with tempfile.TemporaryDirectory() as d:
            p = backup.write_backup(d, "wifi.asp?x=1", 0, parse_forms(HTML)[0])
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("segredo123", txt)
            self.assertIn('"formulario": 0', txt)

    def test_coerce_bool(self):
        self.assertTrue(backup.coerce_bool("on"))
        self.assertFalse(backup.coerce_bool(False))


if __name__ == "__main__":
    unittest.main()
