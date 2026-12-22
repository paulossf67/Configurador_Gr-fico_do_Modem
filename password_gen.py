"""Gerador de senha forte de Wi-Fi.

Gera senhas com o módulo ``secrets`` (nunca com gerador comum, que é
previsível). A senha gerada nunca é gravada em arquivo nem em log:
ela só existe na janela e vai para o modem se o usuário clicar em
"Usar esta senha" — e mesmo assim quem aplica é quem chamou a janela,
através do callback ``on_apply``.
"""
import secrets
import string
import tkinter as tk
from tkinter import messagebox, ttk

import ui_style

try:
    from security import password_strength
except ImportError:  # segurança sem o módulo (não deve acontecer)
    def password_strength(pw):
        if not pw:
            return 0
        score = (len(pw) >= 8) + (len(pw) >= 12)
        score += (any(c.islower() for c in pw) and any(c.isupper() for c in pw)) \
            + (any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw))
        return min(score, 4)

try:
    from wifiqr import WifiQrWindow
except ImportError:  # sem QR (qrcode ausente): o botão avisa
    WifiQrWindow = None  # type: ignore[assignment,misc]

MIN_LEN = 8
MAX_LEN = 63  # limite do WPA2
DEFAULT_LEN = 16
SYMBOLS = "!@#$%^&*?"

# ---------- lógica pura (testável sem janela) ----------


def generate_password(length=16, upper=True, lower=True, digits=True, symbols=True):
    """Senha forte com ``secrets``.

    Tamanho fora de 8–63 é ajustado para o limite (o WPA2 não aceita
    menos de 8 nem mais de 63). Garante pelo menos um caractere de
    cada classe ativada e embaralha o resultado. Se nenhuma classe
    for ativada, usa todas.
    """
    try:
        length = int(length)
    except (TypeError, ValueError):
        length = DEFAULT_LEN
    length = max(MIN_LEN, min(MAX_LEN, length))
    classes = []
    if upper:
        classes.append(string.ascii_uppercase)
    if lower:
        classes.append(string.ascii_lowercase)
    if digits:
        classes.append(string.digits)
    if symbols:
        classes.append(SYMBOLS)
    if not classes:
        classes = [string.ascii_uppercase, string.ascii_lowercase,
                   string.digits, SYMBOLS]
    rng = secrets.SystemRandom()
    chars = [secrets.choice(c) for c in classes]
    pool = "".join(classes)
    chars += [secrets.choice(pool) for _ in range(length - len(chars))]
    rng.shuffle(chars)
    return "".join(chars)


def password_strength_label(pwd):
    """(rótulo, nota 0–4): "fraca", "média" ou "forte".

    Reusa ``security.password_strength`` (tamanho + variedade de
    caracteres) para a senha gerada ter o mesmo critério do resto
    do programa.
    """
    score = password_strength(pwd or "")
    if score <= 1:
        return "fraca", score
    if score <= 3:
        return "média", score
    return "forte", score


# ---------- janela ----------

_STRENGTH_COLORS = {"fraca": "#dc2626", "média": "#d97706", "forte": "#16a34a"}


class PasswordGenWindow(tk.Toplevel):
    """Janela do gerador. ``on_apply(pwd)`` é chamado ao clicar em
    "Usar esta senha"; sem callback, o botão fica desabilitado."""

    def __init__(self, master, ssid="", on_apply=None):
        super().__init__(master)
        self.title("Gerar senha forte de Wi-Fi")
        self.geometry("480x480")
        self.resizable(False, False)
        ui_style.apply_style(self)
        self.ssid = ssid
        self.on_apply = on_apply
        self._show = False

        ui_style.make_header(self, "Gerar senha forte",
                             "Uma senha difícil de adivinhar para o seu Wi-Fi")

        box = ttk.Frame(self, padding=12)
        box.pack(fill="x")

        ttk.Label(box, text="Senha gerada", font=("", 11, "bold")).pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(4, 2))
        self.pwd = tk.StringVar()
        self.entry = ttk.Entry(row, textvariable=self.pwd, width=32,
                               font=("", 13), show="*")
        self.entry.pack(side="left", fill="x", expand=True)
        self.btn_show = ttk.Button(row, text="Mostrar", command=self._toggle_show)
        self.btn_show.pack(side="left", padx=(6, 0))

        self.strength_lbl = ttk.Label(box, text="", font=("", 11, "bold"))
        self.strength_lbl.pack(anchor="w", pady=(2, 8))

        opts = ttk.LabelFrame(box, text="Como gerar", padding=10)
        opts.pack(fill="x", pady=(0, 8))
        ttk.Label(opts, text="Tamanho").grid(row=0, column=0, sticky="w")
        self.length = tk.IntVar(value=DEFAULT_LEN)
        ttk.Spinbox(opts, from_=MIN_LEN, to=MAX_LEN, width=6,
                    textvariable=self.length).grid(row=0, column=1, sticky="w",
                                                   padx=(6, 0))
        ttk.Label(opts, text="(8 a 63 caracteres)").grid(row=0, column=2,
                                                         sticky="w", padx=(6, 0))
        self.use_upper = tk.BooleanVar(value=True)
        self.use_lower = tk.BooleanVar(value=True)
        self.use_digits = tk.BooleanVar(value=True)
        self.use_symbols = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Letras maiúsculas (A-Z)",
                        variable=self.use_upper).grid(row=1, column=0,
                                                      columnspan=3, sticky="w")
        ttk.Checkbutton(opts, text="Letras minúsculas (a-z)",
                        variable=self.use_lower).grid(row=2, column=0,
                                                      columnspan=3, sticky="w")
        ttk.Checkbutton(opts, text="Números (0-9)",
                        variable=self.use_digits).grid(row=3, column=0,
                                                       columnspan=3, sticky="w")
        ttk.Checkbutton(opts, text="Símbolos (!@#$...)",
                        variable=self.use_symbols).grid(row=4, column=0,
                                                        columnspan=3, sticky="w")

        btns = ttk.Frame(box)
        btns.pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Gerar outra", command=self._generate,
                   style="Accent.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Copiar", command=self._copy).pack(side="left",
                                                                  padx=(0, 6))
        ttk.Button(btns, text="Mostrar QR", command=self._show_qr).pack(side="left")

        apply_row = ttk.Frame(box)
        apply_row.pack(fill="x", pady=(10, 0))
        self.btn_apply = ttk.Button(
            apply_row, text="Usar esta senha", command=self._apply,
            style="Accent.TButton",
            state="normal" if callable(on_apply) else "disabled")
        self.btn_apply.pack(side="left")
        ttk.Label(self, foreground=ui_style.MUTED, wraplength=440,
                  justify="left", text=(
                      "A senha só existe nesta janela e não é gravada em "
                      "nenhum lugar. \"Usar esta senha\" troca a senha do "
                      "Wi-Fi no modem; depois, reconecte seus aparelhos "
                      "com a senha nova."
                  )).pack(padx=12, pady=(4, 10))

        self._generate()

    # ---------- geração ----------
    def _generate(self):
        self.pwd.set(generate_password(
            self.length.get(), self.use_upper.get(), self.use_lower.get(),
            self.use_digits.get(), self.use_symbols.get()))
        self._update_strength()

    def _update_strength(self):
        label, _score = password_strength_label(self.pwd.get())
        self.strength_lbl.config(
            text=f"Força: {label}",
            foreground=_STRENGTH_COLORS[label])

    # ---------- ações ----------
    def _toggle_show(self):
        self._show = not self._show
        self.entry.config(show="" if self._show else "*")
        self.btn_show.config(text="Esconder" if self._show else "Mostrar")

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.pwd.get())

    def _show_qr(self):
        if WifiQrWindow is None:
            messagebox.showinfo(
                "Sem QR Code",
                "O recurso de QR Code não está disponível (falta o qrcode).")
            return
        WifiQrWindow(self, self.ssid, self.pwd.get())

    def _apply(self):
        if callable(self.on_apply):
            self.on_apply(self.pwd.get())
        self.destroy()
