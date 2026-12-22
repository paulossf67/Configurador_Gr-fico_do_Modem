import unittest

import report
import summary


class SummaryTest(unittest.TestCase):
    def test_parse(self):
        txt = "IP da WAN: 177.12.34.56\nTempo ligado: 3 dias 4h\nVersão do firmware: V1.2.3-br"
        s = summary.parse_summary(txt)
        self.assertEqual(s["IP da internet (WAN)"], "177.12.34.56")
        self.assertEqual(s["Firmware"], "V1.2.3-br")
        self.assertIn("Tempo ligado", s)

    def test_vazio(self):
        self.assertEqual(summary.parse_summary("nada aqui"), {})


class ReportTest(unittest.TestCase):
    def test_escapa_html(self):
        doc = report.build_report({"Modelo": "<b>X</b>"}, findings=[("crítico", "WEP")],
                                  devices={"AA:BB:CC:DD:EE:01": {"apelido": "TV", "confiavel": True}})
        self.assertIn("&lt;b&gt;X&lt;/b&gt;", doc)
        self.assertIn("CRÍTICO", doc)
        self.assertIn("AA:BB:CC:DD:EE:01", doc)


if __name__ == "__main__":
    unittest.main()
