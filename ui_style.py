"""Visual do Configurador Gráfico do Modem (Tkinter/ttk).

Um só lugar para cores, fontes e estilos, para todas as janelas ficarem
iguais. Funciona no Windows, no Linux e no macOS: usa o tema "clam"
(que existe em todos eles) e a fonte Segoe UI no Windows, com fallback
para a fonte padrão do sistema nos outros.

Dois temas: claro (o de sempre, azul) e escuro. O tema é guardado em
`config.json`, junto com as outras configurações, e a janela principal
abre já no tema salvo. `set_theme(janela, escuro)` troca na hora e
reaplica os estilos em todas as janelas abertas.

Tamanho da letra: guardado em `config.json` na chave "fonte" (8–16,
padrão 10). `apply_style()` e `set_theme()` aplicam o tamanho salvo (ou o
tamanho passado no argumento) aos estilos ttk e aos widgets tk comuns.
`saved_font_size()` lê o tamanho salvo; `set_font_size()` muda o tamanho
da sessão. O QR Code continua com fundo branco nos dois temas, de
propósito, para o celular ler.

Paleta clara (com contraste bom para ler):
  azul principal #2563eb, fundo #eef2f7, cartões brancos,
  texto #1e293b, texto secundário #64748b, borda #dbe2ea.
Paleta escura:
  azul principal #3b82f6, fundo #0f172a, superfícies #1e293b,
  texto #f1f5f9, texto secundário #94a3b8, borda #334155.
Nada aqui muda o comportamento do programa, só a aparência.
"""
import json
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

LIGHT = {
    "primary": "#2563eb", "primary_dark": "#1d4ed8", "primary_light": "#dbeafe",
    "bg": "#eef2f7", "surface": "#ffffff", "text": "#1e293b", "muted": "#64748b",
    "border": "#dbe2ea", "danger": "#dc2626", "danger_dark": "#b91c1c",
    "success": "#16a34a", "status_bg": "#e2e8f0", "tab_bg": "#e2e8f0",
    "tab_selected_bg": "#ffffff", "tab_selected_fg": "#1d4ed8",
    "button_bg": "#f8fafc", "button_active": "#e2e8f0",
    "button_disabled_bg": "#f1f5f9", "disabled_fg": "#94a3b8",
    "heading_bg": "#e2e8f0", "scrollbar_bg": "#e2e8f0",
    "accent_disabled_bg": "#93c5fd", "danger_disabled_bg": "#fca5a5",
    "subtitle": "#dbeafe",
}
DARK = {
    "primary": "#3b82f6", "primary_dark": "#2563eb", "primary_light": "#1e3a5f",
    "bg": "#0f172a", "surface": "#1e293b", "text": "#f1f5f9", "muted": "#94a3b8",
    "border": "#334155", "danger": "#ef4444", "danger_dark": "#dc2626",
    "success": "#22c55e", "status_bg": "#1e293b", "tab_bg": "#0f172a",
    "tab_selected_bg": "#1e293b", "tab_selected_fg": "#60a5fa",
    "button_bg": "#1e293b", "button_active": "#334155",
    "button_disabled_bg": "#1e293b", "disabled_fg": "#64748b",
    "heading_bg": "#0f172a", "scrollbar_bg": "#334155",
    "accent_disabled_bg": "#1e40af", "danger_disabled_bg": "#7f1d1d",
    "subtitle": "#bfdbfe",
}
THEMES = {"light": LIGHT, "dark": DARK}

# Aliases com os nomes da versão enviada (_LIGHT/_DARK), para quem
# importa por esses nomes.
_LIGHT = LIGHT
_DARK = DARK

# Compatibilidade: os nomes antigos continuam sendo a paleta clara.
PRIMARY = LIGHT["primary"]
PRIMARY_DARK = LIGHT["primary_dark"]
PRIMARY_LIGHT = LIGHT["primary_light"]
BG = LIGHT["bg"]
SURFACE = LIGHT["surface"]
TEXT = LIGHT["text"]
MUTED = LIGHT["muted"]
BORDER = LIGHT["border"]
DANGER = LIGHT["danger"]
DANGER_DARK = LIGHT["danger_dark"]
SUCCESS = LIGHT["success"]

FONT = "Segoe UI" if sys.platform == "win32" else ""
FONT_SIZE = 10
TITLE_SIZE = 15
SECTION_SIZE = 11

# Tamanho da letra em vigor nesta sessão. None = ainda não decidido:
# vale o que está salvo em config.json (chave "fonte").
_session_font_size = None


def _clamp_font_size(size):
    """Tamanho da letra válido: inteiro entre 8 e 16 (padrão 10)."""
    try:
        size = int(size)
    except (TypeError, ValueError):
        return FONT_SIZE if FONT_SIZE else 10
    return max(8, min(16, size))


def set_font_size(size):
    """Fixa o tamanho da letra desta sessão (não grava em config.json)."""
    global FONT_SIZE, _session_font_size
    FONT_SIZE = _clamp_font_size(size)
    _session_font_size = FONT_SIZE
    return FONT_SIZE


def saved_font_size():
    """Tamanho da letra guardado em config.json ("fonte", 8–16; padrão 10)."""
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 10
    if not isinstance(data, dict):
        return 10
    return _clamp_font_size(data.get("fonte", 10))


def saved_appearance():
    """(tema, tamanho da letra) guardados em config.json.

    `saved_theme()` continua devolvendo só o tema ("dark"/"light"), porque
    o app e os testes comparam o valor direto com a string; o tamanho da
    letra vem junto aqui, ou em `saved_font_size()`.
    """
    return saved_theme(), saved_font_size()

# Tema em vigor nesta sessão. None = ainda não decidido: vale o que está
# salvo em config.json (o mesmo arquivo das outras configurações).
_theme_override = None


def _settings_path():
    """O config.json das configurações (mesmo caminho que app.py usa)."""
    return Path(os.environ.get("APPDATA", Path.home())) / "ConfiguradorModem" / "config.json"


def saved_theme():
    """Tema guardado em config.json: "dark" ou "light" (padrão)."""
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "light"
    return "dark" if isinstance(data, dict) and data.get("theme") == "dark" else "light"


def set_theme_name(name):
    """Fixa o tema desta sessão sem tocar em nenhuma janela."""
    global _theme_override
    _theme_override = "dark" if name == "dark" else "light"


def _active_name():
    if _theme_override is not None:
        return _theme_override
    name = saved_theme()
    set_theme_name(name)
    return name


def is_dark():
    """True se o tema em vigor é o escuro."""
    return _active_name() == "dark"


def palette(dark=None):
    """Dicionário de cores do tema. Sem argumento, usa o tema em vigor."""
    if dark is None:
        return THEMES[_active_name()]
    return THEMES["dark" if dark else "light"]


def theme_colors(dark):
    """Alias de palette(dark), para os testes e para quem prefere o nome."""
    return palette(dark)


def _font(size=None, bold=False):
    """Fonte da interface; sem nome de família fora do Windows (usa a padrão).

    Sem `size`, usa o tamanho da letra em vigor (o salvo em config.json,
    ou o fixado por `set_font_size()`). Tamanhos explícitos (título,
    seção) continuam fixos, como antes.
    """
    if size is None:
        size = FONT_SIZE
    if FONT:
        return (FONT, size, "bold" if bold else "normal")
    return ("", size, "bold" if bold else "normal")


def apply_style(root, font_size=None):
    """Aplica o tema e os estilos a uma janela (Tk ou Toplevel).

    Os estilos ttk são os mesmos para todas as janelas do programa, então
    reaplicar aqui atualiza até as janelas já abertas. Os widgets tk
    comuns (Canvas, Text, Listbox), que guardam a cor neles mesmos, são
    atualizados por _apply_to_tree.

    `font_size`: tamanho da letra a aplicar (8–16). Sem ele, vale o
    tamanho da sessão (fixado por `set_font_size()`) ou, se ainda não
    houver, o salvo em config.json. O tamanho aplicado fica valendo
    para as próximas janelas.
    """
    if font_size is not None:
        set_font_size(font_size)
    elif _session_font_size is None:
        set_font_size(saved_font_size())
    pal = palette()
    root.configure(background=pal["bg"])
    try:
        root.option_add("*Font", _font())
        # Lista suspensa do Combobox (é um Listbox interno do clam).
        root.option_add("*TCombobox*Listbox.background", pal["surface"])
        root.option_add("*TCombobox*Listbox.foreground", pal["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", pal["primary"])
        root.option_add("*TCombobox*Listbox.selectForeground", "white")
        # Fontes nomeadas do Tk: valem para os widgets tk que não passam
        # por estilo ttk (aba de texto, caixas de diálogo, etc.).
        import tkinter.font as tkfont
        for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont"):
            try:
                tkfont.nametofont(name).configure(size=FONT_SIZE)
            except tk.TclError:
                pass
    except tk.TclError:
        pass
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure("TFrame", background=pal["bg"])
    style.configure("White.TFrame", background=pal["surface"])
    style.configure("TLabel", background=pal["bg"], foreground=pal["text"], font=_font())
    style.configure("Muted.TLabel", background=pal["bg"], foreground=pal["muted"])
    style.configure("Section.TLabel", background=pal["bg"], foreground=pal["text"],
                    font=_font(SECTION_SIZE, bold=True))
    style.configure("WhiteSection.TLabel", background=pal["surface"], foreground=pal["text"],
                    font=_font(SECTION_SIZE, bold=True))
    style.configure("White.TLabel", background=pal["surface"], foreground=pal["text"],
                    font=_font())
    style.configure("WhiteMuted.TLabel", background=pal["surface"], foreground=pal["muted"],
                    font=_font())
    style.configure("Title.TLabel", background=pal["primary"], foreground="white",
                    font=_font(TITLE_SIZE, bold=True))
    style.configure("Subtitle.TLabel", background=pal["primary"], foreground=pal["subtitle"],
                    font=_font(9))
    style.configure("Status.TLabel", background=pal["status_bg"], foreground=pal["text"],
                    font=_font(9), padding=(8, 2))
    style.configure("Field.TLabel", background=pal["surface"], foreground=pal["text"],
                    font=_font())
    style.configure("Card.TLabelframe", background=pal["surface"], bordercolor=pal["border"],
                    relief="solid", borderwidth=1)
    style.configure("Card.TLabelframe.Label", background=pal["surface"],
                    foreground=pal["primary_dark"], font=_font(SECTION_SIZE, bold=True))
    # Botões um pouco mais compactos (padding 8x4 em vez de 10x6):
    # a janela principal tem 3 linhas de botões na 1.7.0 e a largura
    # de 980 px não comporta os rótulos com o padding antigo.
    style.configure("TButton", font=_font(), padding=(8, 4),
                    background=pal["button_bg"], foreground=pal["text"],
                    bordercolor=pal["border"])
    style.map("TButton",
              background=[("active", pal["button_active"]),
                          ("disabled", pal["button_disabled_bg"])],
              foreground=[("disabled", pal["disabled_fg"])])
    style.configure("Accent.TButton", background=pal["primary"], foreground="white",
                    bordercolor=pal["primary_dark"], font=_font(bold=True))
    style.map("Accent.TButton",
              background=[("active", pal["primary_dark"]),
                          ("disabled", pal["accent_disabled_bg"])],
              foreground=[("disabled", "white")])
    style.configure("Danger.TButton", background=pal["danger"], foreground="white",
                    bordercolor=pal["danger_dark"])
    style.map("Danger.TButton",
              background=[("active", pal["danger_dark"]),
                          ("disabled", pal["danger_disabled_bg"])],
              foreground=[("disabled", "white")])
    style.configure("TEntry", fieldbackground=pal["surface"], foreground=pal["text"],
                    bordercolor=pal["border"], lightcolor=pal["primary"],
                    darkcolor=pal["border"], padding=4,
                    insertcolor=pal["text"])
    style.configure("TCombobox", fieldbackground=pal["surface"], foreground=pal["text"],
                    bordercolor=pal["border"], padding=4)
    # Combobox readonly (ex.: o de operadora/modelo): sem este mapa o
    # clam pinta o campo com o cinza padrão, claro até no tema escuro.
    style.map("TCombobox",
              fieldbackground=[("readonly", pal["surface"])],
              foreground=[("readonly", pal["text"])])
    style.configure("TCheckbutton", background=pal["bg"], foreground=pal["text"], font=_font())
    # Checkbutton sobre cartão branco (ex.: "Lembrar senha" no cartão
    # de conexão): sem este estilo o clam pinta o fundo com o cinza da
    # janela. Veio da versão enviada.
    style.configure("White.TCheckbutton", background=pal["surface"], foreground=pal["text"],
                    font=_font())
    style.configure("TRadiobutton", background=pal["bg"], foreground=pal["text"], font=_font())
    style.configure("TNotebook", background=pal["bg"], bordercolor=pal["border"])
    style.configure("TNotebook.Tab", background=pal["tab_bg"], foreground=pal["muted"],
                    font=_font(), padding=(14, 6))
    style.map("TNotebook.Tab",
              background=[("selected", pal["tab_selected_bg"])],
              foreground=[("selected", pal["tab_selected_fg"])])
    style.configure("TNotebook.Client", background=pal["surface"])
    style.configure("Treeview", background=pal["surface"], foreground=pal["text"],
                    fieldbackground=pal["surface"], bordercolor=pal["border"],
                    rowheight=26, font=_font())
    style.configure("Treeview.Heading", background=pal["heading_bg"], foreground=pal["text"],
                    font=_font(bold=True), relief="flat")
    style.map("Treeview", background=[("selected", pal["primary"])],
              foreground=[("selected", "white")])
    style.configure("TScrollbar", background=pal["scrollbar_bg"], bordercolor=pal["border"],
                    troughcolor=pal["bg"])
    style.configure("TSeparator", background=pal["border"])
    style.configure("TSpinbox", fieldbackground=pal["surface"], foreground=pal["text"],
                    bordercolor=pal["border"], padding=4)
    _apply_to_tree(root)
    return style


def set_theme(root, dark, font_size=None):
    """Troca o tema na hora (True = escuro) e reaplica em tudo.

    `font_size` (opcional, 8–16) troca também o tamanho da letra; sem
    ele, o tamanho em vigor é mantido.
    """
    set_theme_name("dark" if dark else "light")
    apply_style(root, font_size=font_size)


# Cores que contam como "texto secundário" quando fixas no código
# (ex.: foreground="#666" na 1.6.0, foreground=ui_style.MUTED na versão
# enviada): na troca de tema passam a usar o cinza do tema em vigor.
_MUTED_VALUES = {"#666", "#666666", LIGHT["muted"], DARK["muted"]}


def _apply_to_widget(w, pal):
    """Atualiza um widget tk que guarda a cor nele mesmo (ttk usa estilos)."""
    try:
        if getattr(w, "_is_header", False):
            w.configure(background=pal["primary"])
            for child in w.winfo_children():
                if isinstance(child, tk.Label):
                    fg = "white" if getattr(child, "_header_title", False) else pal["subtitle"]
                    child.configure(background=pal["primary"], foreground=fg)
            return
        if isinstance(w, tk.Canvas):
            if getattr(w, "qr_canvas", False):
                # O QR Code precisa do fundo branco para o celular ler;
                # só a borda segue o tema.
                w.configure(highlightbackground=pal["border"])
            else:
                w.configure(background=pal["surface"],
                            highlightbackground=pal["border"])
        elif isinstance(w, tk.Text):
            w.configure(background=pal["surface"], foreground=pal["text"],
                        insertbackground=pal["text"],
                        selectbackground=pal["primary"], selectforeground="white",
                        font=_font())
        elif isinstance(w, tk.Listbox):
            style_listbox(w)
        elif isinstance(w, ttk.Label):
            # Etiquetas com cinza fixo no código (ex.: schedule.py):
            # passam a usar o cinza do tema em vigor.
            if w.cget("foreground") in _MUTED_VALUES:
                w.configure(foreground=pal["muted"])
        elif isinstance(w, (tk.Label, tk.Button, tk.Checkbutton, tk.Radiobutton,
                            tk.Entry, tk.Spinbox)):
            # Widgets tk com fonte própria: seguem o tamanho da letra.
            # (Os rótulos do cabeçalho azul ficam de fora: têm fonte
            # própria de título e já são tratados acima.)
            if getattr(w.master, "_is_header", False):
                return
            try:
                w.configure(font=_font())
            except tk.TclError:
                pass
            if isinstance(w, tk.Label) and w.cget("foreground") in _MUTED_VALUES:
                w.configure(foreground=pal["muted"])
    except tk.TclError:
        pass


def _apply_to_tree(widget):
    """Percorre a janela (e as janelas filhas abertas) atualizando os widgets tk."""
    pal = palette()
    for w in widget.winfo_children():
        _apply_to_widget(w, pal)
        _apply_to_tree(w)


def make_header(parent, title, subtitle):
    """Faixa azul no topo da janela, com título e subtítulo brancos."""
    pal = palette()
    bar = tk.Frame(parent, bg=pal["primary"])
    bar._is_header = True
    title_lbl = tk.Label(bar, text=title, bg=pal["primary"], fg="white",
                         font=_font(TITLE_SIZE, bold=True), anchor="w")
    title_lbl._header_title = True
    title_lbl.pack(side="top", fill="x", padx=14, pady=(10, 0))
    tk.Label(bar, text=subtitle, bg=pal["primary"], fg=pal["subtitle"],
             font=_font(9), anchor="w").pack(
                 side="top", fill="x", padx=14, pady=(0, 10))
    bar.pack(fill="x")
    return bar


def style_listbox(listbox, dark=None):
    """Deixa uma Listbox com a cara do resto do programa."""
    pal = palette(dark)
    listbox.configure(background=pal["surface"], foreground=pal["text"],
                      selectbackground=pal["primary"], selectforeground="white",
                      highlightthickness=0, relief="flat", borderwidth=0,
                      font=_font(), activestyle="none")
    return listbox
