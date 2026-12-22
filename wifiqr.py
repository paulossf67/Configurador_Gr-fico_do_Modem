"""Janela que mostra um QR Code para celulares entrarem no Wi-Fi."""
import html
import secrets
import tempfile
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

import qrcode

import ui_style


def wifi_payload(ssid, password, security="WPA2", hidden=False):
    esc = lambda s: "".join("\\" + c if c in '\\;,":' else c for c in s)
    if security == "Aberta" or not password:
        return f"WIFI:T:nopass;S:{esc(ssid)};{'H:true;' if hidden else ''};"
    t = security if security in ("WPA2", "WPA3", "WPA", "WEP") else "WPA"
    return f"WIFI:T:{t};S:{esc(ssid)};P:{esc(password)};{'H:true;' if hidden else ''};"


def generate_password(n=12, symbols=False):
    """Senha fácil de ditar: sem letras/números parecidos (0/O, 1/l/I)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    if symbols:
        alphabet += "!@#$%*?"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def qr_svg(payload, size=320):
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(payload)
    qr.make(fit=True)
    m = qr.get_matrix()
    n = len(m)
    cells = "".join(f'<rect x="{x}" y="{y}" width="1" height="1"/>'
                    for y, row in enumerate(m) for x, on in enumerate(row) if on)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
            f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/>'
            f'<g fill="#000">{cells}</g></svg>')


def print_sheet(ssid, password, security="WPA2", hidden=False, open_browser=True, auto_print=False):
    """Gera uma folha para imprimir (QR Code + nome + senha) e abre no navegador.

    Por padrão NÃO imprime sozinho: a folha abre no navegador e o usuário
    clica em Imprimir. Passe auto_print=True para manter o comportamento
    antigo (imprimir ao abrir).
    """
    e = html.escape
    onload = ' onload="window.print()"' if auto_print else ""
    page = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Wi-Fi</title>
<style>body{{font-family:Arial,sans-serif;text-align:center;margin:40px}}
.card{{display:inline-block;border:2px solid #000;border-radius:16px;padding:28px 40px}}
h1{{margin:0 0 4px}}p{{margin:6px 0;font-size:18px}}.v{{font-size:26px;font-weight:bold;letter-spacing:1px}}
@media print{{.no{{display:none}}}}</style></head><body{onload}>
<div class="card"><h1>Wi-Fi</h1><p>Aponte a câmera do celular para conectar</p>
{qr_svg(wifi_payload(ssid, password, security, hidden))}
<p>Rede</p><p class="v">{e(ssid)}</p>
<p>Senha</p><p class="v">{e(password) if password else "(sem senha)"}</p></div>
<p class="no"><button onclick="window.print()">Imprimir</button></p></body></html>"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = Path(tempfile.gettempdir()) / f"wifi_qr_imprimir-{stamp}.html"
    path.write_text(page, encoding="utf-8")
    if open_browser:
        webbrowser.open(path.as_uri())
    return path


class WifiQrWindow(tk.Toplevel):
    def __init__(self, master, ssid="", password=""):
        super().__init__(master)
        self.title("QR Code do Wi-Fi")
        self.resizable(False, False)
        ui_style.apply_style(self)
        self.ssid = tk.StringVar(value=ssid)
        self.pwd = tk.StringVar(value=password)
        self.sec = tk.StringVar(value="WPA2")
        self.hidden = tk.BooleanVar(value=False)
        self.show = tk.BooleanVar(value=False)
        f = ttk.Frame(self, padding=10)
        f.pack()
        ttk.Label(f, text="Nome da rede (SSID)").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.ssid, width=30).grid(row=0, column=1, pady=2)
        ttk.Label(f, text="Senha do Wi-Fi").grid(row=1, column=0, sticky="w")
        self.pe = ttk.Entry(f, textvariable=self.pwd, width=30, show="*")
        self.pe.grid(row=1, column=1, pady=2)
        ttk.Checkbutton(f, text="Mostrar senha", variable=self.show,
                        command=lambda: self.pe.config(show="" if self.show.get() else "*")
                        ).grid(row=2, column=1, sticky="w")
        ttk.Label(f, text="Segurança").grid(row=3, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.sec, state="readonly", width=12,
                     values=["WPA2", "WPA3", "WPA", "WEP", "Aberta"]).grid(row=3, column=1, sticky="w", pady=2)
        ttk.Checkbutton(f, text="Rede oculta", variable=self.hidden).grid(row=4, column=1, sticky="w")
        bt = ttk.Frame(f)
        bt.grid(row=5, column=0, columnspan=2, pady=(6, 0), sticky="w")
        ttk.Button(bt, text="Gerar senha nova", style="Accent.TButton", command=lambda: (self.pwd.set(generate_password()),
                   self.show.set(True), self.pe.config(show=""))).pack(side="left", padx=(0, 6))
        ttk.Button(bt, text="Imprimir", command=lambda: print_sheet(
            self.ssid.get(), self.pwd.get(), self.sec.get(), self.hidden.get())).pack(side="left")
        # O QR Code precisa do fundo branco para o celular ler, nos dois
        # temas; qr_canvas avisa a troca de tema para não pintar o fundo.
        self.canvas = tk.Canvas(f, width=300, height=300, bg="white", highlightthickness=1,
                            highlightbackground=ui_style.palette()["border"])
        self.canvas.qr_canvas = True
        self.canvas.grid(row=6, column=0, columnspan=2, pady=8)
        # Cinza do tema (ui_style.MUTED), como na versão enviada; a
        # troca de tema atualiza a cor por _apply_to_widget. O QR
        # continua com fundo branco nos dois temas, de propósito.
        self.msg = ttk.Label(f, text="Aponte a câmera do celular para o código.",
                             foreground=ui_style.MUTED)
        self.msg.grid(row=7, column=0, columnspan=2)
        for v in (self.ssid, self.pwd, self.sec, self.hidden):
            v.trace_add("write", lambda *_: self.draw())
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        if not self.ssid.get().strip():
            self.msg.config(text="Aponte a câmera do celular para o código.")
            c.create_text(150, 150, text="Digite o nome da rede")
            return
        pwd = self.pwd.get()
        if 1 <= len(pwd) <= 7 and self.sec.get() in ("WPA", "WPA2", "WPA3"):
            self.msg.config(text="Senha WPA precisa de 8 a 63 caracteres.")
            c.create_text(150, 150, text="Senha muito curta")
            return
        self.msg.config(text="Aponte a câmera do celular para o código.")
        qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(wifi_payload(self.ssid.get(), pwd, self.sec.get(), self.hidden.get()))
        qr.make(fit=True)
        m = qr.get_matrix()
        n = len(m)
        s = max(1, 300 // n)
        off = (300 - s * n) // 2
        for y, row in enumerate(m):
            for x, on in enumerate(row):
                if on:
                    c.create_rectangle(off + x * s, off + y * s, off + (x + 1) * s,
                                       off + (y + 1) * s, fill="black", outline="black")
