import unittest

import credits


class CreditsTest(unittest.TestCase):
    def test_texto_do_rodape(self):
        t = credits.footer_text()
        self.assertIn("Paulo Sérgio dos Santos Fontes", t)
        self.assertIn("(79) 98805-6632", t)
        self.assertIn("79988056632", t)


class LogoTest(unittest.TestCase):
    def test_arquivos_do_logo_existem(self):
        for nome in ("logo_paulo_rodape.png", "logo_paulo_sobre.png"):
            self.assertTrue(credits.logo_path(nome).is_file(), nome)

    def test_carrega_e_tem_o_tamanho_esperado(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.addCleanup(root.destroy)
        img = credits.load_logo(root, "logo_paulo_sobre.png")
        self.assertIsNotNone(img, "o logo não carregou")
        self.assertEqual((img.width(), img.height()), (200, 200))

    def test_logo_pertence_a_janela_certa_mesmo_com_outra_raiz_destruida(self):
        import tkinter as tk
        try:
            antiga = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        antiga.destroy()  # deixa uma "janela padrão" velha para trás
        nova = tk.Tk()
        self.addCleanup(nova.destroy)
        img = credits.load_logo(nova, "logo_paulo_rodape.png")
        self.assertIsNotNone(img)
        tk.Label(nova, image=img).pack()  # falharia com "image pyimageN doesn't exist"
        nova.update()

    def test_arquivo_faltando_nao_derruba(self):
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.addCleanup(root.destroy)
        self.assertIsNone(credits.load_logo(root, "nao_existe.png"))


if __name__ == "__main__":
    unittest.main()
