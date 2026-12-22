"""Modo Simples: só o essencial do Wi-Fi, para quem não entende de rede.

Abre depois de conectar (usa a conexão já aberta do app): mostra o
nome e a senha atuais do Wi-Fi, troca a senha, reinicia o modem e
mostra o QR Code. Tudo grande e com poucas palavras.

Como lê/troca o Wi-Fi sem inventar nada:
  - Driver com wifi()/set_wifi() (Intelbras): usa esses métodos.
  - Driver genérico (HTML): procura a página do Wi-Fi nos nomes das
    páginas do modem, lê os formulários dela com parse_forms e acha o
    SSID e a senha pelos nomes dos campos. Se não achar, avisa em vez
    de inventar valores.

Segue o padrão de netscan.NetworkWindow: o trabalho roda numa thread
e só enfileira resultados; a interface só é tocada pelo loop principal,
via after().
"""
import json
import logging
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import profiles
import ui_style
from history_log import log_event
from modem import SessionExpired, parse_forms
from profiles import app_dir
from wifiqr import WifiQrWindow

try:
    from password_gen import PasswordGenWindow
except ImportError:  # sem password_gen, o botão avisa
    PasswordGenWindow = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)

WIFI_PAGE_WORDS = ("wi-fi", "wifi", "wireless", "wlan")
REBOOT_WORDS = ("reiniciar", "reboot", "restart")
NOT_FOUND_MSG = "Não consegui ler o Wi-Fi deste modem. Use o menu normal."


class WifiNotFound(Exception):
    """Não foi possível ler (ou trocar) o Wi-Fi deste modem."""


class RebootNotSupported(Exception):
    """O modem não tem reinício pelo programa."""


# ---------- lógica pura (testável sem janela) ----------

def find_wifi_page(pages):
    """Acha a página do Wi-Fi no menu do modem. Retorna (nome, página)."""
    for name, page in (pages or {}).items():
        low = name.lower()
        if any(w in low for w in WIFI_PAGE_WORDS):
            return name, page
    return None, None


def find_wifi_fields(forms):
    """Acha (form, campo_ssid, campo_senha) nos formulários de uma página.

    SSID: campo de texto cujo nome tem "ssid", "wireless" ou termina
    em "_name". Senha: campo de senha, ou campo de texto chamado psk/
    pass/senha/key. Prefere um formulário que tenha os dois; senão,
    um que tenha só o SSID (rede aberta, sem senha).
    """
    ssid_only = None
    for form in forms:
        ssid = pwd = None
        for f in form.fields:
            n = f.name.lower()
            if (ssid is None and f.kind == "text"
                    and ("ssid" in n or "wireless" in n
                         or n == "name" or n.endswith("_name"))):
                ssid = f
            if (pwd is None
                    and (f.kind == "password"
                         or (f.kind == "text"
                             and any(k in n for k in ("psk", "pass", "senha", "key"))))):
                pwd = f
        if ssid is not None:
            if pwd is not None:
                return form, ssid, pwd
            if ssid_only is None:
                ssid_only = (form, ssid, None)
    if ssid_only:
        return ssid_only
    return None, None, None


def _form_values(form):
    """Valores originais de um formulário (para não zerar os outros campos)."""
    values = {}
    for f in form.fields:
        if f.kind == "checkbox":
            if f.checked:
                values[f.name] = f.value or "on"
        elif f.kind == "radio":
            if f.checked:
                values[f.name] = f.value
        else:
            values[f.name] = f.value
    return values


def build_wifi_values(form, pwd_field_name, new_password):
    """Valores para enviar: os originais, só com a senha trocada."""
    values = _form_values(form)
    values[pwd_field_name] = new_password
    return values


def read_wifi(modem):
    """Lê o Wi-Fi atual. Retorna dict com ssid, password e o necessário
    para trocar a senha depois. Levanta WifiNotFound ou ModemError."""
    if callable(getattr(modem, "wifi", None)) and callable(getattr(modem, "set_wifi", None)):
        return read_wifi_intelbras(modem)
    return read_wifi_generic(modem)


def read_wifi_intelbras(modem):
    nets = modem.wifi()
    if not nets:
        raise WifiNotFound("O modem não informou nenhuma rede Wi-Fi.")
    # A primeira rede (2,4 GHz) é a principal; se o modem tiver mais
    # de uma com nome diferente, use o menu normal para as outras.
    net = nets[0]
    return {"kind": "intelbras", "ssid": net.get("ssid", ""),
            "password": net.get("key_plain", "") or "",
            "banda": net.get("banda", ""), "net": net}


def read_wifi_generic(modem):
    _name, page = find_wifi_page(getattr(modem, "pages", {}) or {})
    if page is None:
        raise WifiNotFound(NOT_FOUND_MSG)
    html = modem.get(page)
    forms = parse_forms(html)
    form, ssid_f, pwd_f = find_wifi_fields(forms)
    if form is None:
        # Página de login = a sessão expirou (o modem pede login de novo).
        if any(f.kind == "password" for fm in forms for f in fm.fields):
            raise SessionExpired()
        raise WifiNotFound(NOT_FOUND_MSG)
    return {"kind": "generic", "ssid": ssid_f.value,
            "password": pwd_f.value if pwd_f is not None else "",
            "page": page, "form": form,
            "pwd_field": pwd_f.name if pwd_f is not None else None}


def change_wifi_password(modem, wifi, new_password):
    """Troca a senha do Wi-Fi. Faz backup antes (mesmo formato e pasta
    do backup do app). Retorna o dict do Wi-Fi com a senha nova."""
    if wifi["kind"] == "intelbras":
        save_simple_backup_intelbras(modem)
        modem.set_wifi(wifi["net"], password=new_password)
        modem.apply()
    else:
        if not wifi.get("pwd_field"):
            raise WifiNotFound("Esta rede não tem campo de senha. Use o menu normal.")
        save_simple_backup(modem, wifi["page"], wifi["form"])
        values = build_wifi_values(wifi["form"], wifi["pwd_field"], new_password)
        modem.submit(wifi["page"], wifi["form"], values)
    out = dict(wifi)
    out["password"] = new_password
    return out


def reboot_modem(modem):
    """Reinicia o modem. Usa reboot() quando existe (Intelbras); senão,
    abre a página de reinício do menu. Levanta RebootNotSupported."""
    if callable(getattr(modem, "reboot", None)):
        modem.reboot()
        return True
    for name, page in (getattr(modem, "pages", {}) or {}).items():
        if any(w in name.lower() for w in REBOOT_WORDS):
            modem.get(page)
            return True
    raise RebootNotSupported("Este modem não tem reinício pelo programa.")


# ---------- backup (mesmo formato e pasta do app) ----------

def _backups_dir():
    fn = getattr(profiles, "backups_dir", None)
    if callable(fn):
        try:
            return Path(fn())
        except Exception:  # noqa: BLE001
            pass
    return Path(app_dir()) / "backups"


def save_simple_backup(modem, page, form):
    """Backup genérico: valores originais da página (senha mascarada).

    Retorna o caminho do backup, ou None se não conseguir gravar
    (a troca continua e só fica registrado no log, como no app).
    """
    folder = _backups_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        orig = {f.name: ("***" if f.kind == "password" else f.value)
                for f in form.fields}
        stem = Path(page.split("?")[0]).stem or "wifi"
        path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{stem}.json"
        path.write_text(json.dumps({"pagina": page, "valores_originais": orig},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        return path
    except OSError as e:
        logger.warning("Não foi possível gravar o backup em %s: %s", folder, e)
        return None


def save_simple_backup_intelbras(modem):
    """Backup Intelbras: lista de redes (mesmo formato que o restaurar
    do app entende). A senha não é guardada, como no app."""
    folder = _backups_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        data = [{"id": n.get("id"), "banda": n.get("banda"), "ssid": n.get("ssid"),
                 "enabled": n.get("enabled"), "broadcast": n.get("broadcast")}
                for n in modem.wifi()]
        path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-wifi-intelbras.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
    except OSError as e:
        logger.warning("Não foi possível gravar o backup em %s: %s", folder, e)
        return None


# ---------- janela ----------

class SimpleWindow(tk.Toplevel):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.modem = app.modem
        self.title("Modo simples — Wi-Fi")
        self.geometry("520x640")
        ui_style.apply_style(self)
        self._queue = queue.Queue()
        self._running = False
        self._wifi = None
        self._show_pwd = False

        ui_style.make_header(self, "Modo simples", "Só o essencial do seu Wi-Fi")

        card = ttk.LabelFrame(self, text="Seu Wi-Fi agora", padding=14,
                              style="Card.TLabelframe")
        card.pack(fill="x", padx=12, pady=(12, 6))
        ttk.Label(card, text="Nome do Wi-Fi", style="White.TLabel").pack(anchor="w")
        self.ssid_lbl = ttk.Label(card, text="...", style="White.TLabel",
                                  font=("", 15, "bold"))
        self.ssid_lbl.pack(anchor="w", pady=(0, 10))
        ttk.Label(card, text="Senha", style="White.TLabel").pack(anchor="w")
        row = ttk.Frame(card, style="White.TFrame")
        row.pack(fill="x")
        self.pwd_lbl = ttk.Label(row, text="...", style="White.TLabel",
                                 font=("", 15, "bold"))
        self.pwd_lbl.pack(side="left")
        self.btn_show = ttk.Button(row, text="Mostrar", command=self._toggle_pwd)
        self.btn_show.pack(side="left", padx=(10, 0))
        self.info = ttk.Label(card, text="Carregando...", style="WhiteMuted.TLabel",
                              wraplength=440, justify="left")
        self.info.pack(anchor="w", pady=(10, 0))

        box = ttk.Frame(self, padding=12)
        box.pack(fill="x")
        ttk.Label(box, text="Nova senha do Wi-Fi", font=("", 11, "bold")).pack(anchor="w")
        self.new_pwd = tk.StringVar()
        self.new_entry = ttk.Entry(box, textvariable=self.new_pwd, width=30, show="*")
        self.new_entry.pack(anchor="w", pady=(4, 8))
        self.btn_change = ttk.Button(box, text="Trocar senha", command=self._change_password,
                                     style="Accent.TButton", state="disabled")
        self.btn_change.pack(anchor="w", pady=(0, 10))
        # "Gerar senha" fica aqui, e não na janela principal: a 3ª linha
        # da principal já pede 1078 px dos 1080, e o botão não cabia sem
        # cortar o "Ocultar técnicos". Aqui ele cai direto na troca de
        # senha que já existe (mesma confirmação, mesmo backup).
        self.btn_gen = ttk.Button(box, text="Gerar senha forte...",
                                  command=self._open_password_gen, state="disabled")
        self.btn_gen.pack(anchor="w", pady=(0, 10))
        self.btn_reboot = ttk.Button(box, text="Reiniciar o modem", command=self._reboot,
                                     style="Danger.TButton", state="disabled")
        self.btn_reboot.pack(anchor="w", pady=(0, 10))
        self.btn_qr = ttk.Button(box, text="QR Code do Wi-Fi", command=self._show_qr,
                                 state="disabled")
        self.btn_qr.pack(anchor="w")
        # Cinza do tema (ui_style.MUTED), como na versão enviada; a
        # troca de tema atualiza a cor por _apply_to_widget.
        ttk.Label(self, foreground=ui_style.MUTED, wraplength=470, justify="left", text=(
            "A senha nova vale para todos os aparelhos. Depois de trocar, "
            "reconecte o celular e o computador no Wi-Fi com a senha nova."
        )).pack(padx=12, pady=(4, 10))

        self._load()

    # ---------- trabalho em segundo plano ----------
    def _start_job(self, work, done):
        self._running = True

        def target():
            try:
                res, err = work(), None
            except Exception as e:  # noqa: BLE001
                res, err = None, e
                logger.error("Erro no Modo Simples: %s", e)
            self._queue.put((done, res, err))
        threading.Thread(target=target, daemon=True).start()
        self.after(100, self._poll)

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                done, res, err = self._queue.get_nowait()
                try:
                    done(res, err)
                except Exception:  # noqa: BLE001
                    logger.exception("Erro ao concluir tarefa do Modo Simples")
        except queue.Empty:
            pass
        if self._running:
            self.after(100, self._poll)

    def _set_actions(self, enabled):
        st = "normal" if enabled else "disabled"
        for b in (self.btn_change, self.btn_gen, self.btn_reboot, self.btn_qr):
            b.config(state=st)
        self.new_entry.config(state=st)

    # ---------- carregar ----------
    def _load(self):
        self._set_actions(False)
        self._start_job(lambda: read_wifi(self.modem), self._on_loaded)

    def _on_loaded(self, wifi, err):
        self._running = False
        if not self.winfo_exists():
            return
        if err:
            if isinstance(err, WifiNotFound):
                self.info.config(text=str(err))
                return  # janela fica aberta, com os botões desligados
            if isinstance(err, SessionExpired) or "Sessão expirada" in str(err):
                messagebox.showwarning("Sessão expirada", "Conecte-se novamente.")
            else:
                messagebox.showerror("Erro", str(err))
            self.destroy()
            return
        self._wifi = wifi
        self.ssid_lbl.config(text=wifi["ssid"] or "(sem nome)")
        self._show_password()
        extra = f"  (rede {wifi['banda']})" if wifi.get("banda") else ""
        self.info.config(text=f"Conectado ao modem.{extra}")
        self._set_actions(True)

    # ---------- mostrar/esconder senha ----------
    def _show_password(self):
        if not self._wifi:
            return
        pwd = self._wifi["password"]
        self.pwd_lbl.config(text=pwd if self._show_pwd else ("•" * len(pwd) if pwd else "(sem senha)"))
        self.btn_show.config(text="Esconder" if self._show_pwd else "Mostrar")

    def _toggle_pwd(self):
        self._show_pwd = not self._show_pwd
        self._show_password()

    # ---------- trocar senha ----------
    def _open_password_gen(self):
        """Abre o gerador com o SSID atual.

        A senha escolhida cai na troca de senha que já existe: o
        on_apply só preenche o campo e chama _change_password, que faz
        a confirmação, o backup e a troca em segundo plano. A senha
        gerada nunca vai para log ou arquivo.
        """
        if PasswordGenWindow is None:
            messagebox.showwarning("Gerar senha",
                                   "O módulo do gerador de senha não está instalado.")
            return
        if not self._wifi:
            return
        PasswordGenWindow(self, ssid=self._wifi["ssid"],
                          on_apply=self._apply_generated)

    def _apply_generated(self, pwd):
        self.new_pwd.set(pwd or "")
        self._change_password()

    def _change_password(self):
        if not self._wifi:
            return
        new = self.new_pwd.get().strip()
        if not new:
            messagebox.showwarning("Senha vazia", "Digite a nova senha do Wi-Fi.")
            return
        if len(new) < 8 or len(new) > 63:
            messagebox.showwarning("Senha inválida",
                                   "A senha do Wi-Fi precisa de 8 a 63 caracteres.")
            return
        if new == self._wifi["password"]:
            messagebox.showinfo("Senha igual", "A senha nova é igual à atual.")
            return
        if not messagebox.askyesno(
                "Trocar a senha?",
                "A senha do Wi-Fi vai mudar para todos os aparelhos.\n"
                "Depois, reconecte o celular e o computador com a senha nova."):
            return
        self._set_actions(False)
        self.info.config(text="Trocando a senha...")
        wifi = self._wifi
        self._start_job(lambda: change_wifi_password(self.modem, wifi, new),
                        self._on_changed)

    def _on_changed(self, wifi, err):
        self._running = False
        if not self.winfo_exists():
            return
        self._set_actions(True)
        if err:
            self.info.config(text="")
            messagebox.showerror("Erro", str(err))
            return
        self._wifi = wifi
        self._show_password()
        self.new_pwd.set("")
        self.info.config(text="Senha trocada.")
        # Histórico: só o nome da rede, nunca a senha.
        log_event("Trocar senha do Wi-Fi",
                  f"Rede {wifi.get('ssid', '')} — senha alterada (Modo Simples)")
        messagebox.showinfo("Senha trocada",
                            "Senha trocada. Reconecte seus aparelhos com a senha nova.")
        self._show_qr()

    # ---------- reiniciar ----------
    def _reboot(self):
        if not messagebox.askyesno(
                "Reiniciar o modem?",
                "O modem vai desligar e ligar de novo.\n"
                "Pode levar 1 ou 2 minutos. Depois, o Wi-Fi volta sozinho."):
            return
        self._set_actions(False)
        self.info.config(text="Reiniciando...")
        self._start_job(lambda: reboot_modem(self.modem), self._on_rebooted)

    def _on_rebooted(self, _res, err):
        self._running = False
        if not self.winfo_exists():
            return
        self._set_actions(True)
        self.info.config(text="")
        if err:
            if isinstance(err, RebootNotSupported):
                messagebox.showinfo("Sem reinício", str(err))
            else:
                messagebox.showerror("Erro", str(err))
            return
        log_event("Reiniciar modem", "Reinício pelo Modo Simples")
        messagebox.showinfo("Reiniciando",
                            "O modem está reiniciando.\n"
                            "Aguarde 1 ou 2 minutos e reconecte o Wi-Fi.")
        self.app.disconnect()  # a sessão morre com o reinício
        self.destroy()

    # ---------- QR ----------
    def _show_qr(self):
        if self._wifi:
            WifiQrWindow(self, self._wifi["ssid"], self._wifi["password"])
