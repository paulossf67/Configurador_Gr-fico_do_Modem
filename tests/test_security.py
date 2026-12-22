import unittest

import security
from modem import parse_forms

HTML = """<form>
<select name="wlAuthMode"><option value="0">Open</option><option value="1" selected>WEP</option></select>
<input type="checkbox" name="wps_enable" value="1" checked>
<input type="checkbox" name="upnp_enable" value="1">
</form>"""


class SecurityTest(unittest.TestCase):
    def test_audit(self):
        res = security.audit_forms(parse_forms(HTML), "wifi")
        niveis = [n for n, _ in res]
        self.assertIn(security.CRITICAL, niveis)           # WEP
        self.assertTrue(any("WPS" in m for _, m in res))
        self.assertFalse(any("UPnP" in m for _, m in res))  # desligado

    def test_senha(self):
        self.assertTrue(security.password_findings("admin", "admin"))
        self.assertEqual(security.password_findings("admin", "Zq9!kLm2#x"), [])

    def test_forca(self):
        self.assertEqual(security.password_strength("admin"), 0)
        self.assertEqual(security.password_strength("Zq9!kLm2#xPw"), 4)


if __name__ == "__main__":
    unittest.main()
