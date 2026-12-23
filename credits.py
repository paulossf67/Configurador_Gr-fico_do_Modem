"""Créditos do desenvolvedor (rodapé da janela principal e aba Sobre)."""
import sys
from pathlib import Path

DEVELOPER = "Paulo Sérgio dos Santos Fontes"
PHONE = "(79) 98805-6632"
PIX = "79988056632"  # chave Pix (telefone)


def logo_path(name):
    """Caminho de uma imagem da pasta 'imagens' (também dentro do .exe do PyInstaller)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / "imagens" / name


def load_logo(master, name):
    """PhotoImage do logo, ou None se o arquivo faltar (o programa abre mesmo sem o logo).

    `master` é a janela dona da imagem: sem ele o Tk usa a "janela padrão", que pode ser
    outra (ou já destruída) e a imagem some com "image pyimageN doesn't exist".
    Quem chama precisa guardar a imagem em um atributo, senão o Tk a descarta.
    """
    import tkinter as tk
    try:
        return tk.PhotoImage(master=master, file=str(logo_path(name)))
    except (tk.TclError, OSError):
        return None


def footer_text():
    return f"Desenvolvido por {DEVELOPER}  —  Tel.: {PHONE}  —  Pix para doação: {PIX}"
