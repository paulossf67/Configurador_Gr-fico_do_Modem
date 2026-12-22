"""Configurador Gráfico do Modem."""
import ipaddress
import json
import logging
import logging.handlers
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from backup_actions import BackupMixin
from connections import ConnectionsMixin
from settings_store import keyring
import devices
import profiles
import ui_style
from netscan import NetworkWindow
from wifiqr import WifiQrWindow
import intelbras_ui
from find_modem import FindModemWindow
from history_log import HistoryWindow, load_events, log_event
from modem import (AuthError, LockedError, NetworkError, html_to_text, make_modem,
                   parse_forms)
from schedule import ScheduleWindow, Scheduler, scheduler_state_path
from simple_mode import SimpleWindow
from profiles import app_dir, label, load_profiles

try:
    import diagnostics
except ImportError:  # sem diagnostics, o botão mostra um aviso
    diagnostics = None
try:
    import security
except ImportError:  # sem security, não há medidor de força nem achados de senha
    security = None
try:
    import updater
except ImportError:  # sem updater, a verificação de atualização avisa
    updater = None
try:
    import network_map
except ImportError:  # sem network_map, o botão do mapa mostra um aviso
    network_map = None
try:
    import activity_report
except ImportError:  # sem activity_report, o botão do relatório avisa
    activity_report = None
try:
    import speed_history
except ImportError:  # sem speed_history, o botão da velocidade avisa
    speed_history = None
try:
    import device_alerts
except ImportError:  # sem device_alerts, o alerta de aparelho novo avisa
    device_alerts = None
import netscan

__version__ = "1.10.0"

logger = logging.getLogger(__name__)


def log_path():
    return app_dir() / "configurador.log"


def setup_logging():
    """Configura o log em arquivo com rotação (chamado só ao iniciar o programa)."""
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    try:
        handler = logging.handlers.RotatingFileHandler(
            log_path(), maxBytes=512_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter(fmt))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
    except OSError:
        logging.basicConfig(level=logging.INFO, format=fmt)

try:
    from modem import sanitize_html
    _SANITIZE_FALLBACK = False
except ImportError:  # modem.sanitize_html ainda não existe: fallback mínimo
    _SANITIZE_FALLBACK = True

    def sanitize_html(html):
        """Fallback: mascara valores de senha e números de série."""
        html = re.sub(r"(?i)(type=['\"]?password['\"]?[^>]*value=['\"])[^'\"]*",
                      r"\1***", html)
        html = re.sub(r"(?i)(serial[^<>\n]{0,40}?[:=>'\"\s])([A-Z0-9]{8,})",
                      r"\1***", html)
        return html


def _invalid_profiles():
    return getattr(profiles, "INVALID_PROFILES", []) or []


# Caminho das configurações. Fica neste módulo (e não só em
# settings_store) para os testes poderem trocar o arquivo com
# mock.patch.object(app, "SETTINGS", ...). Os mixins usam as funções
# de settings_store, que apontam para o mesmo arquivo em produção.
SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "ConfiguradorModem" / "config.json"


def load_settings():
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    # Um config.json com JSON válido que não seja um objeto (ex.: [] ou
    # "x") também devolve {}, para não quebrar a inicialização.
    return data if isinstance(data, dict) else {}


def save_settings(data):
    """Guarda perfil, IP, usuário e tema. A senha nunca é gravada.

    Mescla com o que já está no arquivo, para uma gravação não apagar
    a outra (ex.: conectar não pode apagar o tema salvo).
    """
    try:
        merged = load_settings()
        merged.update(data)
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


class App(ConnectionsMixin, BackupMixin, tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Configurador Gráfico do Modem {__version__}")
        # 1080x760: a 1.8.0 tem 3 linhas de botões + barra de status, e
        # a 980x700 da 1.6.0 espremia a 2ª e a 3ª linhas para fora da
        # janela (o empacotador corta os últimos widgets quando o
        # conteúdo pede mais altura que a janela). A largura foi de 980
        # para 1080 na 1.8.0 porque a 2ª linha ganhou "Mapa da rede" e
        # "Relatório" (9 botões).
        self.geometry("1080x760")
        self.minsize(880, 580)
        ui_style.apply_style(self)
        self._apply_font_size()
        self.modem = None
        self._failed_logins = 0
        self._lock_until = 0.0
        self.pwd_findings = []
        self.profiles = load_profiles()
        self.page = None
        self.pages = {}
        self._menu_names = []
        self.html = ""
        self.forms = []
        self.vars = {}  # (form_idx, name) -> tk.Variable
        self._job_queue = queue.Queue()
        if _SANITIZE_FALLBACK:
            logger.warning("modem.sanitize_html não encontrado; usando fallback mínimo")
        self._build()
        self.after(100, self._poll_jobs)
        # Agendador: só age com um modem conectado; morre com o programa.
        # O estado (datas de disparo) é guardado em arquivo, para não
        # disparar duas vezes no mesmo dia ao reabrir o programa.
        self.scheduler = Scheduler(lambda: self.modem, on_event=self._on_schedule_event,
                                   state_path=scheduler_state_path())
        self.scheduler.start()
        # Alerta de aparelho novo: o vigia começa com atraso, para não
        # atrasar a abertura nem rodar varredura durante os testes (que
        # não entram no mainloop, então o after não dispara).
        self._watcher = None
        self._new_devices_popup = None
        self._new_devices_pending = []
        self.after(10000, self._start_device_watcher)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if not load_settings().get("boas_vindas"):
            self.after(400, self._welcome)
        invalid = _invalid_profiles()
        if invalid:
            self.status.set(f"{len(invalid)} perfil(is) ignorado(s) (inválido). Veja o log.")
            for entry in invalid:
                if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                    logger.warning("Perfil ignorado: %s (%s)", entry[0], entry[1])
                else:
                    logger.warning("Perfil ignorado: %s", entry)

    # ---------- interface ----------
    def _build(self):
        ui_style.make_header(self, "Configurador do Modem",
                             "Configure seu roteador sem abrir o navegador")
        top = ttk.LabelFrame(self, text="Conexão", padding=12,
                             style="Card.TLabelframe")
        top.pack(fill="x", padx=10, pady=(10, 6))
        self.host = tk.StringVar(value=self.profiles[0].host)
        self.user = tk.StringVar(value=self.profiles[0].user)
        self.pwd = tk.StringVar()
        self.prof = tk.StringVar(value=label(self.profiles[0]))
        ttk.Label(top, text="Operadora / modelo", style="White.TLabel").grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(top, textvariable=self.prof, state="readonly", width=44,
                          values=[label(p) for p in self.profiles])
        cb.grid(row=0, column=1, columnspan=3, sticky="w", padx=(4, 8), pady=(0, 6))
        cb.bind("<<ComboboxSelected>>", lambda _e: self.on_profile())
        ttk.Button(top, text="Procurar modem", command=self.find_modem_window).grid(
            row=0, column=4, columnspan=2, sticky="w", pady=(0, 6))
        for i, (txt, var, show) in enumerate([("IP do modem", self.host, ""),
                                              ("Usuário", self.user, ""),
                                              ("Senha", self.pwd, "*")]):
            ttk.Label(top, text=txt, style="White.TLabel").grid(row=1, column=i * 2, padx=(0, 4), sticky="w")
            e = ttk.Entry(top, textvariable=var, show=show, width=18)
            e.grid(row=1, column=i * 2 + 1, padx=(0, 12))
            if show:
                e.bind("<Return>", lambda _e: self.connect())
        self.btn_conn = ttk.Button(top, text="Conectar", command=self.connect,
                                   style="Accent.TButton")
        self.btn_conn.grid(row=1, column=6)
        ttk.Button(top, text="Não sei a senha", command=self.help_password).grid(
            row=2, column=5, columnspan=2, sticky="e", pady=(6, 0))
        self.hint = ttk.Label(top, text="", style="WhiteMuted.TLabel", wraplength=640, justify="left")
        self.hint.grid(row=2, column=0, columnspan=5, sticky="w", pady=(6, 0))
        saved_row = ttk.Frame(top, style="White.TFrame")
        saved_row.grid(row=3, column=0, columnspan=7, sticky="w", pady=(8, 0))
        ttk.Label(saved_row, text="Conexões salvas", style="White.TLabel").pack(side="left")
        self.conn_name = tk.StringVar()
        self.conn_cb = ttk.Combobox(saved_row, textvariable=self.conn_name, state="readonly", width=24)
        self.conn_cb.pack(side="left", padx=6)
        self.conn_cb.bind("<<ComboboxSelected>>", lambda _e: self.use_saved_connection())
        ttk.Button(saved_row, text="Salvar esta", command=self.save_connection).pack(side="left")
        ttk.Button(saved_row, text="Excluir", command=self.delete_connection).pack(side="left", padx=6)
        self.remember = tk.BooleanVar(value=False)
        if keyring is not None:
            ttk.Checkbutton(saved_row, text="Lembrar senha (Windows)", variable=self.remember,
                            style="White.TCheckbutton").pack(side="left", padx=6)
        self._refresh_connections()

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=10)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Menu", style="Section.TLabel").pack(anchor="w", pady=(2, 6))
        self.menu_filter = tk.StringVar()
        self.menu_filter.trace_add("write", lambda *_a: self._filter_menu())
        self._menu_filter_entry = ttk.Entry(left, textvariable=self.menu_filter, width=24)
        self._menu_filter_entry.pack(fill="x", pady=(0, 6))
        menu_wrap = ttk.Frame(left)
        menu_wrap.pack(fill="y", expand=True)
        self.menu = tk.Listbox(menu_wrap, width=24, height=8, exportselection=False,
                               activestyle="none")
        ui_style.style_listbox(self.menu)
        menu_sb = ttk.Scrollbar(menu_wrap, orient="vertical", command=self.menu.yview)
        self.menu.configure(yscrollcommand=menu_sb.set)
        self.menu.pack(side="left", fill="y", expand=True)
        menu_sb.pack(side="right", fill="y")
        self.menu.bind("<<ListboxSelect>>", lambda _e: self.load_selected())

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)
        self.form_tab = ttk.Frame(self.tabs)
        self.text_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.form_tab, text="Configurações")
        self.tabs.add(self.text_tab, text="Informações da página")
        # Altura fixa de 180 px (o padrão do Tk é 276): o formulário
        # tem rolagem, então nada se perde, e a janela ganha o espaço
        # que as 3 linhas de botões precisam para caber.
        self.canvas = tk.Canvas(self.form_tab, highlightthickness=0, background=ui_style.SURFACE,
                                height=180)
        sb = ttk.Scrollbar(self.form_tab, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas, style="White.TFrame")
        self._canvas_window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfig(self._canvas_window, width=e.width))
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))
        # 8 linhas em vez de 10: a aba rola sozinha, e a janela ganha
        # o espaço que as 3 linhas de botões precisam para caber.
        self.text = tk.Text(self.text_tab, wrap="word", state="disabled", height=8,
                            background=ui_style.SURFACE, foreground=ui_style.TEXT, insertbackground=ui_style.TEXT,
                            relief="flat", borderwidth=0, padx=8, pady=8)
        self.text.pack(fill="both", expand=True)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10, pady=8)
        self.btn_reload = ttk.Button(bar, text="Recarregar", command=self.load_selected, state="disabled")
        self.btn_save = ttk.Button(bar, text="Salvar alterações", command=self.save,
                                   state="disabled", style="Accent.TButton")
        self.btn_dump = ttk.Button(bar, text="Exportar HTML", command=self.dump, state="disabled")
        self.btn_restore = ttk.Button(bar, text="Restaurar backup...", command=self.restore_backup, state="disabled")
        self.btn_out = ttk.Button(bar, text="Sair do modem", command=self.disconnect,
                                  state="disabled", style="Danger.TButton")
        for b in (self.btn_reload, self.btn_save, self.btn_dump, self.btn_restore):
            b.pack(side="left", padx=(0, 6))
        self.btn_out.pack(side="right")
        # Segunda linha: os botões não cabem numa só a 980 px (os dois
        # últimos sumiam cortados). QR, Aparelhos, Mapa da rede, Agendar,
        # Histórico, Relatório, Modo simples, Diagnóstico e Convidados
        # ficam aqui. Na 1.8.0 a janela alargou para 1080 px e os rótulos
        # longos foram encurtados ("QR do Wi-Fi", "Agendar", "Diagnóstico")
        # para a linha caber; sem isso, "Convidados" saía cortado.
        bar2 = ttk.Frame(self)
        bar2.pack(fill="x", padx=10, pady=(0, 8))
        ttk.Button(bar2, text="QR do Wi-Fi", command=self.show_qr).pack(side="left", padx=(0, 4))
        ttk.Button(bar2, text="Aparelhos", command=lambda: NetworkWindow(
            self, self.host.get().strip(), modem=self.modem,
            on_event=lambda a, d: log_event(a, d))).pack(side="left", padx=(0, 4))
        ttk.Button(bar2, text="Mapa da rede", command=self.open_network_map).pack(side="left", padx=(0, 4))
        ttk.Button(bar2, text="Agendar", command=self.open_schedule_window).pack(side="left", padx=(0, 4))
        ttk.Button(bar2, text="Histórico", command=self.open_history).pack(side="left", padx=(0, 4))
        ttk.Button(bar2, text="Relatório", command=self.open_report).pack(side="left", padx=(0, 4))
        self.btn_simple = ttk.Button(bar2, text="Modo simples", command=self.open_simple,
                                     state="disabled")
        self.btn_simple.pack(side="left", padx=(0, 4))
        self.btn_diag = ttk.Button(bar2, text="Diagnóstico", command=self.open_diagnostics,
                                   state="disabled")
        self.btn_diag.pack(side="left", padx=(0, 4))
        # Rótulo curto ("Convidados") para a 2ª linha caber nos 1080 px.
        self.btn_guest = ttk.Button(bar2, text="Convidados", command=self.open_guest,
                                    state="disabled")
        self.btn_guest.pack(side="left", padx=(0, 4))
        # Terceira linha: Backups, Desfazer, tema, Sobre, Aparência, log e
        # atualização. O tema e o Sobre são da 1.6.0; o resto, da enviada.
        bar3 = ttk.Frame(self)
        bar3.pack(fill="x", padx=10, pady=(0, 8))
        self.btn_backups = ttk.Button(bar3, text="Backups", command=self.open_backups)
        self.btn_backups.pack(side="left", padx=(0, 6))
        # Rótulo curto ("Desfazer") para a 3ª linha caber nos 980 px.
        self.btn_undo = ttk.Button(bar3, text="Desfazer", command=self.undo_last,
                                   state="disabled")
        self.btn_undo.pack(side="left", padx=(0, 6))
        self.btn_theme = ttk.Button(
            bar3, text="Modo claro" if ui_style.is_dark() else "Modo escuro",
            command=lambda: toggle_theme(self))
        self.btn_theme.pack(side="left", padx=(0, 6))
        ttk.Button(bar3, text="Sobre", command=lambda: show_about(self)).pack(
            side="left", padx=(0, 6))
        ttk.Button(bar3, text="Aparência", command=self.open_appearance).pack(side="left", padx=(0, 6))
        ttk.Button(bar3, text="Abrir log", command=self.open_log).pack(side="left", padx=(0, 6))
        ttk.Button(bar3, text="Atualização", command=self.check_update).pack(side="left", padx=(0, 6))
        # "Histórico de velocidade" (1.9.0): o rótulo comprido não cabia
        # na 3ª linha (a janela pedia 1146 px e cortava o "Ocultar
        # técnicos"); o rótulo curto "Velocidade" cabe, como os outros
        # encurtados da 1.8.0 ("QR do Wi-Fi", "Agendar", "Diagnóstico").
        ttk.Button(bar3, text="Velocidade",
                   command=self.open_speed_history).pack(side="left", padx=(0, 6))
        self.hide_tech = tk.BooleanVar(value=False)
        # Rótulo curto para a 3ª linha caber nos 980 px.
        ttk.Checkbutton(bar3, text="Ocultar técnicos", variable=self.hide_tech,
                        command=self._rerender).pack(side="right")
        self.status = tk.StringVar(value="Desconectado.")
        ttk.Label(self, textvariable=self.status, anchor="w",
                  style="Status.TLabel").pack(fill="x", side="bottom")
        self._bind_shortcuts()
        self.on_profile()
        saved = load_settings()
        prof = next((p for p in self.profiles if p.id == saved.get("profile")), None)
        if prof:
            self.prof.set(label(prof))
            self.on_profile()
            self.host.set(saved.get("host", prof.host))
            self.user.set(saved.get("user", prof.user))

    def _bind_shortcuts(self):
        """Ctrl+S salva, F5 recarrega, Ctrl+Enter conecta, Ctrl+F filtra o menu."""
        def guarded(fn):
            def handler(_e):
                if self.modem:
                    fn()
                return "break"
            return handler
        self.bind("<Control-s>", guarded(self.save))
        self.bind("<F5>", guarded(self.load_selected))
        self.bind("<Control-Return>", lambda _e: self.connect() if not self.modem else None)
        self.bind("<Control-f>", lambda _e: (self._menu_filter_entry.focus_set(), "break")[1])

    # ---------- utilidades ----------
    def _on_wheel(self, e):
        if self.canvas.bbox("all") and self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _apply_font_size(self):
        """Aplica o tamanho da letra salvo ("fonte", 8–16) aos widgets tk.

        Esforço parcial: o ui_style da 1.8.0 fixa os estilos ttk no
        tamanho 10, então os campos do formulário não mudam; o tamanho
        vale para a aba de texto e para widgets tk criados depois. O
        suporte completo depende do ui_style.
        """
        try:
            size = int(load_settings().get("fonte", 10) or 10)
        except (TypeError, ValueError):
            size = 10
        if size == 10:
            return
        size = max(8, min(16, size))
        try:
            import tkinter.font as tkfont
            for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont"):
                try:
                    tkfont.nametofont(name).configure(size=size)
                except tk.TclError:
                    pass
            self.option_add("*Font", (ui_style.FONT, size) if ui_style.FONT else ("", size))
        except tk.TclError:
            pass

    def _poll_jobs(self):
        """Consome os resultados das threads no loop principal (Tkinter)."""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        while True:
            try:
                done, res, err = self._job_queue.get_nowait()
            except queue.Empty:
                break
            try:
                done(res, err)
            except Exception:  # noqa: BLE001
                logger.exception("Erro ao concluir tarefa em segundo plano")
        self.after(100, self._poll_jobs)

    def run(self, work, done):
        """Executa work() em thread e chama done(resultado, erro) na UI.

        A thread NÃO chama self.after(): ela põe o resultado numa fila e
        o loop principal a consome em _poll_jobs().
        """
        def target():
            try:
                res, err = work(), None
            except Exception as e:  # noqa: BLE001
                res, err = None, e
                logger.error("Erro em tarefa em segundo plano: %s", e)
            self._job_queue.put((done, res, err))
        threading.Thread(target=target, daemon=True).start()

    # ---------- diagnóstico / boas-vindas / convidado / atualização ----------
    def open_diagnostics(self):
        if diagnostics is None:
            messagebox.showwarning("Diagnóstico", "O módulo de diagnóstico não está instalado.")
            return
        if not self.modem:
            messagebox.showwarning("Sem conexão", "Conecte-se primeiro no modem.")
            return
        diagnostics.DiagnosticsWindow(self, self)

    def open_network_map(self):
        """Abre o mapa gráfico da rede.

        O programa não guarda a última lista de aparelhos, então a janela
        faz a varredura sozinha (NetworkMapWindow chama start() quando não
        recebe lista). Funciona mesmo desconectado: o mapa é da rede local,
        não do painel do modem. O IP do modem vai só para desenhar o centro.
        """
        if network_map is None:
            messagebox.showwarning("Mapa da rede", "O módulo do mapa da rede não está instalado.")
            return
        network_map.NetworkMapWindow(self, devices_list=None,
                                     modem_ip=self.host.get().strip())

    def open_report(self):
        """Abre o relatório geral de atividades (histórico + aparelhos novos).

        Lê só arquivos locais (historico.json e devices.json), então abre
        sempre, mesmo desconectado. Senhas nunca aparecem: o relatório
        mascara os detalhes antes de mostrar.
        """
        if activity_report is None:
            messagebox.showwarning("Relatório", "O módulo do relatório não está instalado.")
            return
        try:
            events = load_events(limit=500)
        except Exception:  # noqa: BLE001 — histórico corrompido não pode travar o relatório
            events = []
        try:
            dev_history = devices.load_history()
        except Exception:  # noqa: BLE001
            dev_history = {}
        activity_report.ActivityReportWindow(
            self, activity_report.collect_activities(events, dev_history))

    def open_speed_history(self):
        """Abre o histórico de velocidade com gráfico.

        Lê só o arquivo local (velocidade_historico.json), então abre
        sempre, mesmo desconectado.
        """
        if speed_history is None:
            messagebox.showwarning("Histórico de velocidade",
                                   "O módulo do histórico de velocidade não está instalado.")
            return
        speed_history.SpeedHistoryWindow(self, self)

    def _welcome(self):
        messagebox.showinfo("Bem-vindo", (
            "Configurador Gráfico do Modem\n\n"
            "1) Escolha a operadora/modelo (ou use 'Procurar modem').\n"
            "2) Digite a senha do painel do modem e clique em Conectar.\n"
            "3) Edite as configurações e clique em Salvar. Um backup é feito antes.\n\n"
            "Também há: Aparelhos (quem está na rede), Mapa da rede, "
            "Diagnóstico e segurança, Agendar Wi-Fi, Modo simples e "
            "Relatório (tudo o que foi feito no programa).\n\n"
            "Dica: nunca compartilhe a senha do modem."))
        data = load_settings()
        data["boas_vindas"] = True
        save_settings(data)

    _GUEST = re.compile(r"guest|convidad|visitante|hóspede|hospede", re.I)

    def open_guest(self):
        """Seleciona no menu a página da rede de convidados, se o modem tiver uma."""
        names = [n for n in self._menu_names if self._GUEST.search(n)]
        if not names:
            messagebox.showinfo("Rede de convidados",
                                "Não achei uma página de rede de convidados no menu deste modem.\n"
                                "Veja a página de Wi-Fi: alguns modelos têm essa opção lá dentro.")
            return
        self.menu_filter.set("")
        self.menu.selection_clear(0, "end")
        idx = list(self.menu.get(0, "end")).index(names[0])
        self.menu.selection_set(idx)
        self.menu.see(idx)
        self.load_selected()

    def check_update(self):
        if updater is None:
            messagebox.showwarning("Atualização", "O módulo de atualização não está instalado.")
            return
        data = load_settings()
        repo = data.get("repo_atualizacao") or updater.DEFAULT_REPO
        if not updater.valid_repo(repo):
            repo = simpledialog.askstring(
                "Verificar atualização", "Repositório do GitHub com as versões (usuario/repositorio):",
                parent=self) or ""
            if not updater.valid_repo(repo.strip()):
                if repo:
                    messagebox.showwarning("Repositório inválido", "Use o formato usuario/repositorio.")
                return
            repo = repo.strip()
            data["repo_atualizacao"] = repo
            save_settings(data)
        self.status.set("Verificando atualização...")

        def done(res, err):
            if err:
                self.status.set("Não foi possível verificar atualização.")
                messagebox.showerror("Atualização", f"Falha ao consultar o GitHub:\n{err}")
                return
            tag, url = res
            if tag:
                self.status.set(f"Nova versão disponível: {tag}")
                if messagebox.askyesno("Atualização", f"Há uma nova versão ({tag}). Abrir a página de download?"):
                    webbrowser.open(url)
            else:
                self.status.set("Você já está na versão mais recente.")
                messagebox.showinfo("Atualização", f"Você já usa a versão mais recente ({__version__}).")
        self.run(lambda: updater.check(repo, __version__), done)

    def open_log(self):
        path = log_path()
        if not path.exists():
            messagebox.showinfo("Log", "Ainda não há registro de log.")
            return
        try:
            os.startfile(path)  # noqa: S606 (Windows)
        except (AttributeError, OSError):
            messagebox.showinfo("Log", f"O log está em:\n{path}")

    def open_appearance(self):
        """Tema claro/escuro e tamanho da fonte (valem na próxima abertura)."""
        win = tk.Toplevel(self)
        win.title("Aparência")
        ui_style.apply_style(win)
        win.transient(self)
        cfg = load_settings()
        dark = tk.BooleanVar(value=cfg.get("theme") == "dark" or cfg.get("tema") == "escuro")
        size = tk.IntVar(value=int(cfg.get("fonte", 10)))
        # Alerta de aparelho novo: as variáveis existem sempre, para o
        # apply() não quebrar quando o módulo está ausente.
        alert_cfg = cfg.get("alertas_novo_aparelho") or {}
        if not isinstance(alert_cfg, dict):
            alert_cfg = {}
        alert_on = tk.BooleanVar(value=bool(alert_cfg.get("enabled", True)))
        try:
            alert_min = int(alert_cfg.get("interval_minutes", 10))
        except (TypeError, ValueError):
            alert_min = 10
        alert_interval = tk.IntVar(value=max(1, min(1440, alert_min)))
        ncfg = device_alerts.normalize_cfg(alert_cfg) if device_alerts is not None else {}
        alert_repeat = tk.IntVar(value=ncfg.get("repetir", 4))
        alert_sound = tk.StringVar(value=device_alerts.SOUND_NAMES[ncfg["som"]] if ncfg else "")
        alert_toast = tk.BooleanVar(value=ncfg.get("notificacao", True))
        f = ttk.Frame(win, padding=16)
        f.pack()
        ttk.Checkbutton(f, text="Tema escuro", variable=dark).grid(row=0, column=0, sticky="w", columnspan=2)
        ttk.Label(f, text="Tamanho da letra").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Spinbox(f, from_=8, to=16, width=4, textvariable=size).grid(row=1, column=1, padx=8, pady=(10, 0))
        if device_alerts is not None:
            ttk.Checkbutton(f, text="Avisar quando um aparelho novo entrar na rede",
                            variable=alert_on).grid(row=3, column=0, sticky="w",
                                                    columnspan=2, pady=(12, 0))
            ttk.Label(f, text="Verificar a cada (minutos)").grid(row=4, column=0,
                                                                  sticky="w", pady=(6, 0))
            ttk.Spinbox(f, from_=1, to=1440, width=6,
                        textvariable=alert_interval).grid(row=4, column=1, padx=8,
                                                          pady=(6, 0))
            ttk.Label(f, text="Som do aviso").grid(row=5, column=0, sticky="w", pady=(6, 0))
            snd = ttk.Combobox(f, textvariable=alert_sound, state="readonly", width=18,
                               values=list(device_alerts.SOUND_NAMES.values()))
            snd.grid(row=5, column=1, padx=8, pady=(6, 0))
            ttk.Label(f, text="Repetir o som (vezes)").grid(row=6, column=0, sticky="w", pady=(6, 0))
            ttk.Spinbox(f, from_=0, to=10, width=6, textvariable=alert_repeat).grid(
                row=6, column=1, padx=8, pady=(6, 0))
            ttk.Checkbutton(f, text="Também mostrar notificação do Windows",
                            variable=alert_toast).grid(row=7, column=0, sticky="w",
                                                       columnspan=2, pady=(6, 0))

            def test_sound():
                key = next((k for k, v in device_alerts.SOUND_NAMES.items()
                            if v == alert_sound.get()), "alarme")
                device_alerts.alarm(device_alerts.SOUNDS[key])
            ttk.Button(f, text="Testar som", command=test_sound).grid(
                row=8, column=0, sticky="w", pady=(8, 0))
        else:
            ttk.Label(f, text="Alerta de aparelho novo indisponível (módulo ausente).",
                      foreground=ui_style.MUTED).grid(row=3, column=0, sticky="w",
                                                      columnspan=2, pady=(12, 0))

        def apply():
            data = load_settings()
            # "theme" é a chave que ui_style.saved_theme() e toggle_theme
            # usam; "tema" fica só para compatibilidade com a versão enviada.
            data["theme"] = "dark" if dark.get() else "light"
            try:
                data["fonte"] = max(8, min(16, int(size.get())))
            except (tk.TclError, ValueError):
                data["fonte"] = 10
            if device_alerts is not None:
                try:
                    minutes = max(1, min(1440, int(alert_interval.get())))
                except (tk.TclError, ValueError):
                    minutes = 10
                try:
                    again = max(0, min(10, int(alert_repeat.get())))
                except (tk.TclError, ValueError):
                    again = 4
                sound = next((k for k, v in device_alerts.SOUND_NAMES.items()
                              if v == alert_sound.get()), "alarme")
                data["alertas_novo_aparelho"] = {
                    "enabled": bool(alert_on.get()),
                    "interval_minutes": minutes,
                    "repetir": again, "som": sound,
                    "notificacao": bool(alert_toast.get())}
            save_settings(data)
            win.destroy()
            # Aplica a escolha do alerta na hora (liga, desliga ou muda
            # o intervalo), sem precisar fechar o programa.
            self._start_device_watcher()
            messagebox.showinfo("Aparência", "Pronto. Feche e abra o programa de novo para aplicar.")
        ttk.Button(f, text="Salvar", command=apply, style="Accent.TButton").grid(row=9, column=0, columnspan=2, pady=(14, 0))

    def _rerender(self):
        """Redesenha o formulário sem perder o que já foi digitado."""
        if not self.forms:
            return
        edited = {k: v.get() for k, v in self.vars.items()}
        self.render()
        for k, val in edited.items():
            var = self.vars.get(k)
            if var is not None:
                try:
                    var.set(val)
                except tk.TclError:
                    pass

    def _on_close(self):
        """Para o agendador e o vigia, e fecha a janela."""
        try:
            self.scheduler.stop()
        except AttributeError:
            pass
        try:
            self._stop_device_watcher()
        except Exception:  # noqa: BLE001 — fechar não pode travar
            pass
        self.destroy()

    def _on_schedule_event(self, sched, ok, message):
        # Chamado da thread do agendador: não toca a interface aqui;
        # enfileira como as outras tarefas em segundo plano.
        logger.info("Agendamento: %s", message)
        log_event("Agendamento", message)
        self._job_queue.put((lambda _r, _e, m=message: self.status.set(m), None, None))

    # ---------- alerta de aparelho novo ----------
    def _alert_settings(self):
        """Configuração do alerta: {"enabled": True, "interval_minutes": 10}."""
        return device_alerts.normalize_cfg(load_settings().get("alertas_novo_aparelho"))

    def _start_device_watcher(self):
        """Inicia (ou reinicia) o vigia de aparelhos novos."""
        if device_alerts is None:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._stop_device_watcher()
        cfg = self._alert_settings()
        if not cfg["enabled"]:
            return
        self._watcher = device_alerts.DeviceWatcher(
            lambda h=self.host.get().strip(): self._watch_scan(h),
            lambda: set(devices.load_history().keys()),
            self._on_watcher_new,
            settings={"alertas_novo_aparelho": cfg})
        self._watcher.start()

    def _stop_device_watcher(self):
        watcher = getattr(self, "_watcher", None)
        if watcher is not None:
            watcher.stop()
            self._watcher = None

    def _watch_scan(self, host=""):
        """Varredura para o vigia: tira o modem da lista.

        O scan traz o gateway (o modem); sem filtrar, o vigia avisaria
        do próprio modem como "aparelho novo" na primeira varredura.
        O IP vem como argumento porque esta função roda na thread do
        vigia e não pode ler variáveis do Tk (self.host) de lá.
        """
        rows = netscan.scan()
        if host:
            rows = [r for r in rows if r[0] != host]
        return rows

    def _on_watcher_new(self, new):
        # Chamado na thread do vigia: não toca a interface aqui;
        # enfileira como as outras tarefas em segundo plano.
        self._job_queue.put(
            (lambda _r, _e, n=new: self._show_new_devices(n), None, None))

    def _show_new_devices(self, new):
        """Avisa na interface que aparelhos novos entraram na rede."""
        if not new:
            return
        # Acumula com um aviso já aberto, em vez de abrir outro popup.
        self._new_devices_pending.extend(new)
        popup = getattr(self, "_new_devices_popup", None)
        if popup is not None:
            try:
                if popup.winfo_exists():
                    self._refresh_new_devices_popup()
                    return
            except tk.TclError:
                pass
            self._new_devices_popup = None
        self._start_alarm()
        for d in new:
            nome = (d.get("nome") or "").strip() or "(sem nome)"
            log_event("Aparelho novo", f"{nome} ({d.get('ip', '')})")
        win = tk.Toplevel(self)
        win.title("Aparelho novo na rede")
        ui_style.apply_style(win)
        win.transient(self)
        self._new_devices_popup = win
        self._bring_to_front(win)
        win.protocol("WM_DELETE_WINDOW", self._close_new_devices_popup)
        ttk.Label(win, text="Aparelho(s) novo(s) na rede:",
                  font=("", 11, "bold")).pack(anchor="w", padx=12, pady=(12, 4))
        self._new_devices_text = tk.Text(win, width=56, height=8, wrap="word",
                                         state="disabled", relief="flat",
                                         borderwidth=0, padx=4, pady=4)
        self._new_devices_text.pack(fill="both", expand=True, padx=12)
        self._refresh_new_devices_popup()
        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=12, pady=(4, 12))
        ttk.Button(btns, text="Ver aparelhos",
                   command=self._open_devices_from_alert,
                   style="Accent.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Ignorar",
                   command=self._ignore_new_devices).pack(side="left")

    def _bring_to_front(self, win):
        """Traz o aviso para a frente de todas as janelas (mesmo com o app minimizado)."""
        try:
            self.deiconify()
            win.lift()
            win.attributes("-topmost", True)
            win.focus_force()
            win.after(1500, lambda: win.winfo_exists() and win.attributes("-topmost", False))
        except tk.TclError:
            pass

    def _start_alarm(self):
        """Toca o alarme agora e repete a cada 10 s até o aviso ser fechado (máx. 5 vezes)."""
        cfg = self._alert_settings()
        self._alarm_tones = device_alerts.SOUNDS[cfg["som"]]
        self._alarm_total = self._alarm_left = 1 + cfg["repetir"]
        if cfg["notificacao"]:
            device_alerts.notify("Aparelho novo na rede", self._toast_text())
        if getattr(self, "_alarm_job", None) is None:
            self._alarm_tick()

    def _toast_text(self):
        names = [((d.get("nome") or "").strip() or d.get("ip", "?")) for d in self._new_devices_pending]
        return ", ".join(names[:3]) + (f" e mais {len(names) - 3}" if len(names) > 3 else "")

    def _alarm_tick(self):
        self._alarm_job = None
        popup = getattr(self, "_new_devices_popup", None)
        try:
            open_ = popup is not None and popup.winfo_exists()
        except tk.TclError:
            open_ = False
        if self._alarm_left <= 0 or not open_ and self._alarm_left != self._alarm_total:
            return
        self._alarm_left -= 1
        if self._alarm_tones:
            device_alerts.alarm(self._alarm_tones)
        if self._alarm_left > 0:
            self._alarm_job = self.after(int(device_alerts.ALARM_EVERY_SECONDS * 1000), self._alarm_tick)

    def _stop_alarm(self):
        job = getattr(self, "_alarm_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._alarm_job = None
        self._alarm_left = 0

    def _refresh_new_devices_popup(self):
        """Reescreve a lista do popup com os aparelhos acumulados."""
        text = self._new_devices_text
        lines = []
        for d in self._new_devices_pending:
            nome = (d.get("nome") or "").strip() or "(sem nome)"
            lines.append(f"{nome} — {d.get('ip', '')} — {d.get('mac', '')}")
        text.config(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", "\n".join(lines))
        text.config(state="disabled")

    def _open_devices_from_alert(self):
        """Fecha o aviso e abre a janela de aparelhos."""
        self._close_new_devices_popup()
        NetworkWindow(self, self.host.get().strip(), modem=self.modem,
                      on_event=lambda a, d: log_event(a, d))

    def _ignore_new_devices(self):
        """Marca os aparelhos do aviso como conhecidos e fecha.

        Eles entram no histórico de aparelhos, então o vigia não avisa
        deles de novo.
        """
        try:
            history = devices.load_history()
            devices.update_history(
                history, [{"mac": d["mac"]} for d in self._new_devices_pending
                          if d.get("mac")])
            devices.save_history(history)
        except Exception:  # noqa: BLE001 — ignorar não pode travar o programa
            logger.exception("Não consegui marcar os aparelhos como conhecidos")
        self._close_new_devices_popup()

    def _close_new_devices_popup(self):
        self._stop_alarm()
        popup = getattr(self, "_new_devices_popup", None)
        self._new_devices_pending = []
        self._new_devices_popup = None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def open_schedule_window(self):
        ScheduleWindow(self)

    def open_history(self):
        HistoryWindow(self)

    def set_connected(self, on):
        st = "normal" if on else "disabled"
        for b in (self.btn_reload, self.btn_save, self.btn_dump, self.btn_restore,
                  self.btn_out, self.btn_simple, self.btn_diag, self.btn_undo, self.btn_guest):
            b.config(state=st)
        self.btn_conn.config(state="disabled" if on else "normal")

    def open_simple(self):
        """Abre o Modo Simples (só com a conexão já aberta)."""
        if not self.modem:
            messagebox.showwarning("Sem conexão", "Conecte-se primeiro no modem.")
            return
        SimpleWindow(self, self)

    # ---------- ações ----------
    def current_profile(self):
        for p in self.profiles:
            if label(p) == self.prof.get():
                return p
        logger.warning("Perfil '%s' não encontrado; voltando para %s",
                       self.prof.get(), self.profiles[0].name)
        self.prof.set(label(self.profiles[0]))
        return self.profiles[0]

    def on_profile(self):
        p = self.current_profile()
        self.host.set(p.host)
        self.user.set(p.user)
        warn = "" if p.verified else ("⚠ Perfil experimental: nunca testado em um modem real. "
                                     "Será feito backup antes de salvar, mas use com cuidado.\n")
        self.hint.config(text=warn + p.hint)
        self.refresh_menu(dict(p.pages))

    def refresh_menu(self, pages):
        self.pages = pages
        self._menu_names = list(pages)
        self._filter_menu()

    def _filter_menu(self, *_a):
        q = self.menu_filter.get().strip().lower() if hasattr(self, "menu_filter") else ""
        self.menu.delete(0, "end")
        for name in self._menu_names:
            if not q or q in name.lower():
                self.menu.insert("end", name)

    def find_modem_window(self):
        """Abre a janela que procura o modem sozinho na rede."""

        def on_choose(host, prof):
            self.prof.set(label(prof))
            self.on_profile()
            self.host.set(host)
            self.status.set(f"Modem encontrado em {host}: {prof.name}")

        FindModemWindow(self, self.profiles, on_choose)

    def show_qr(self):
        ssid = pwd = ""
        for (fi, name), v in self.vars.items():  # pré-preenche se a página Wi-Fi estiver aberta
            n = name.lower()
            if not ssid and "ssid" in n and "hid" not in n and isinstance(v, tk.StringVar):
                ssid = v.get()
            if not pwd and ("pass" in n or "key" in n or "psk" in n) and isinstance(v, tk.StringVar):
                pwd = v.get()
        WifiQrWindow(self, ssid, pwd)

    def help_password(self):
        hint = self.current_profile().hint
        messagebox.showinfo("Não sei a senha", (
            (hint + "\n\n" if hint else "") +
            "1) Procure a senha na etiqueta do modem, na caixa, na fatura ou no app da operadora.\n\n"
            "2) Se alguém já trocou a senha, pergunte a essa pessoa.\n\n"
            "3) Ligue para a operadora e peça a senha de acesso do modem.\n\n"
            "4) Último recurso: reset de fábrica. Segure o botão Reset com um clipe "
            "por cerca de 10 segundos. ATENÇÃO: apaga o nome e a senha do Wi-Fi e "
            "as demais configurações. Anote-os antes.\n\n"
            "Não fique tentando senhas: o modem bloqueia o login por alguns "
            "minutos após várias tentativas erradas."))

    def connect(self):
        host, user, pwd = self.host.get().strip(), self.user.get(), self.pwd.get()
        prof = self.current_profile()
        if not (host and user and pwd):
            messagebox.showwarning("Dados incompletos", "Informe IP, usuário e senha.")
            return
        try:
            ipaddress.ip_address(host)
        except ValueError:
            messagebox.showwarning("IP inválido", f"'{host}' não é um endereço IP válido.")
            self.status.set("IP inválido.")
            return
        if self._lock_until > time.time():
            messagebox.showwarning("Aguarde", "O modem bloqueou o login por excesso de tentativas. "
                                   f"Tente de novo em {int(self._lock_until - time.time())} segundos.")
            return
        if self._failed_logins >= 3 and not messagebox.askyesno(
                "Cuidado com o bloqueio",
                f"Já houve {self._failed_logins} tentativas com senha errada. "
                "Muitos modems bloqueiam o login por alguns minutos após 4 ou 5 erros.\n\n"
                "Tem certeza que a senha está certa? (Veja 'Não sei a senha'.)"):
            return
        self.status.set("Conectando...")
        self.btn_conn.config(state="disabled")
        m = make_modem(host, prof)

        def done(_r, err):
            if err:
                self.btn_conn.config(state="normal")
                self.status.set("Falha ao conectar.")
                logger.error("Falha ao conectar em %s: %s", host, err)
                self._login_failed(err)
                return
            self._failed_logins = 0
            self.modem = m
            data = load_settings()
            data.update({"profile": prof.id, "host": host, "user": user})
            save_settings(data)
            self.pwd_findings = security.password_findings(user, pwd) if security is not None else []
            self.refresh_menu(dict(m.pages))
            self.set_connected(True)
            self.status.set("Conectado.")
            self.pwd.set("")  # não manter a senha na memória da interface
            if user.lower() == "admin" and pwd.lower() in ("admin", "1234", "password", "12345678"):
                messagebox.showwarning("Senha insegura", "Este modem usa usuário e senha de acesso padrão. "
                                       "Qualquer pessoa na sua rede poderia alterá-lo.\n"
                                       "Troque a senha de acesso no painel do modem.")
            self.menu.selection_set(0)
            self.load_selected()
        self.run(lambda: m.login(user, pwd), done)

    def _login_failed(self, err):
        """Mensagem específica por tipo de erro (senha, bloqueio, rede)."""
        if isinstance(err, LockedError):
            wait = err.seconds or 300
            self._lock_until = time.time() + wait
            self.status.set(f"Login bloqueado pelo modem por {wait} s.")
            messagebox.showwarning("Login bloqueado", f"{err}\nTente de novo depois desse tempo.")
        elif isinstance(err, AuthError):
            self._failed_logins += 1
            self.status.set(f"Senha recusada ({self._failed_logins} tentativa(s)).")
            if messagebox.askyesno("Senha recusada", f"{err}\n\nQuer ver dicas para achar a senha?"):
                self.help_password()
        elif isinstance(err, NetworkError):
            messagebox.showerror("Sem comunicação", f"{err}\n\nConfira se o IP está certo e se você está "
                                 "conectado à rede do modem (use 'Procurar modem').")
        else:
            messagebox.showerror("Erro", str(err))

    def disconnect(self):
        if self.modem:
            m, self.modem = self.modem, None
            threading.Thread(target=m.logout, daemon=True).start()
        self.pwd.set("")
        self.set_connected(False)
        self.status.set("Desconectado.")

    def load_selected(self):
        sel = self.menu.curselection()
        if not sel or not self.modem:
            return
        name = self.menu.get(sel[0])
        page = self.page = self.pages[name]
        if getattr(self.modem, "custom", False):
            self.btn_dump.config(state="disabled")
            self.status.set(f"Carregando {name}...")
            intelbras_ui.show(self, self.page)
            return
        self.btn_dump.config(state="normal")
        self.status.set(f"Carregando {name}...")

        modem = self.modem

        def done(html, err):
            if self.page != page or self.modem is not modem:
                return  # resposta velha: o usuário já mudou de página ou desconectou
            if err:
                self.status.set("Erro ao carregar.")
                logger.error("Erro ao carregar %s: %s", name, err)
                messagebox.showerror("Erro", str(err))
                return
            marker = getattr(modem.profile, "logged_out_marker", "txtUser")
            if marker and marker in html:
                self.disconnect()
                messagebox.showwarning("Sessão expirada", "Conecte-se novamente.")
                return
            self.html = html
            self.forms = parse_forms(html)
            self.render()
            self.status.set(f"{name} carregado.")
        self.run(lambda: modem.get(page), done)

    def render(self):
        for w in self.inner.winfo_children():
            w.destroy()
        self.vars.clear()
        row = 0
        for fi, form in enumerate(self.forms):
            visible = [f for f in form.fields if f.kind != "hidden"]
            for f in form.fields:
                if f.kind == "hidden":
                    self.vars[(fi, f.name)] = tk.StringVar(value=f.value)
            seen_radio = set()
            for f in visible:
                key = (fi, f.name)
                text = f.label or f.name
                if self.hide_tech.get() and not f.label:
                    # campo sem rótulo = técnico: some da tela, mas continua no envio
                    if key not in self.vars:
                        if f.kind == "checkbox":
                            self.vars[key] = tk.BooleanVar(value=f.checked)
                        elif f.kind == "radio":
                            self.vars[key] = tk.StringVar(value=next(
                                (g.value for g in visible if g.name == f.name and g.checked), ""))
                        else:
                            self.vars[key] = tk.StringVar(value=f.value)
                    continue
                if f.kind == "radio":
                    if f.name not in seen_radio:
                        seen_radio.add(f.name)
                        self.vars[key] = tk.StringVar(
                            value=next((g.value for g in visible
                                        if g.name == f.name and g.checked), ""))
                        ttk.Label(self.inner, text=text, style="Field.TLabel").grid(row=row, column=0, sticky="nw", padx=6, pady=3)
                        box = ttk.Frame(self.inner)
                        box.grid(row=row, column=1, sticky="w")
                        for g in (g for g in visible if g.name == f.name and g.kind == "radio"):
                            ttk.Radiobutton(box, text=g.value, value=g.value,
                                            variable=self.vars[key]).pack(side="left", padx=4)
                        row += 1
                    continue
                ttk.Label(self.inner, text=text, style="Field.TLabel").grid(row=row, column=0, sticky="w", padx=6, pady=3)
                if f.kind == "checkbox":
                    v = tk.BooleanVar(value=f.checked)
                    self.vars[key] = v
                    ttk.Checkbutton(self.inner, variable=v).grid(row=row, column=1, sticky="w")
                elif f.kind == "select":
                    v = tk.StringVar(value=f.value)
                    self.vars[key] = v
                    shown = [t or val for val, t in f.options]
                    cb = ttk.Combobox(self.inner, state="readonly", values=shown, width=34)
                    sel = next((i for i, (val, _t) in enumerate(f.options) if val == f.value), -1)
                    if sel >= 0:
                        cb.current(sel)
                    cb._opts = f.options
                    cb.bind("<<ComboboxSelected>>",
                            lambda _e, cb=cb, v=v: v.set(cb._opts[cb.current()][0]))
                    cb.grid(row=row, column=1, sticky="w")
                else:
                    v = tk.StringVar(value=f.value)
                    self.vars[key] = v
                    ttk.Entry(self.inner, textvariable=v, width=36,
                              show="*" if f.kind == "password" else "").grid(row=row, column=1, sticky="w")
                    if f.kind == "password" and re.search(r"wpa|psk|wlkey|preshared", f.name, re.I):
                        meter = ttk.Label(self.inner, style="Field.TLabel")
                        meter.grid(row=row, column=2, sticky="w", padx=6)
                        self._bind_strength(v, meter)
                row += 1
            if visible:
                ttk.Separator(self.inner).grid(row=row, column=0, columnspan=2, sticky="ew", pady=6)
                row += 1
        if not self.forms:
            ttk.Label(self.inner, text="Esta página não tem campos editáveis.\n"
                      "Veja a aba 'Informações da página'.",
                      style="Field.TLabel").grid(padx=10, pady=10)
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", html_to_text(self.html))
        self.text.config(state="disabled")

    @staticmethod
    def _bind_strength(var, label_widget):
        if security is None:
            return
        names = ("muito fraca", "fraca", "razoável", "boa", "forte")
        colors = ("#dc2626", "#dc2626", "#b45309", "#16a34a", "#16a34a")

        def update(*_a):
            if not label_widget.winfo_exists():
                return
            s = security.password_strength(var.get())
            label_widget.config(text=f"Senha {names[s]}" if var.get() else "", foreground=colors[s])
        var.trace_add("write", update)
        update()

    # ---------- salvar / backup / restaurar ----------
    def _form_values(self, fi, form):
        values = {}
        for f in form.fields:
            v = self.vars.get((fi, f.name))
            if v is None:
                continue
            if f.kind == "checkbox":
                if v.get():
                    values[f.name] = f.value or "on"
            else:
                values[f.name] = v.get()
        return values

    def _form_original_values(self, fi, form):
        orig = {}
        for f in form.fields:
            if f.kind == "checkbox":
                if f.checked:
                    orig[f.name] = f.value or "on"
            elif f.kind == "radio":
                if f.checked:
                    orig[f.name] = f.value
            else:
                orig[f.name] = f.value
        return orig

    def save(self):
        if not self.forms:
            messagebox.showinfo("Nada a salvar", "Esta página não tem campos editáveis.")
            return
        changed = []
        for fi, form in enumerate(self.forms):
            if not any(x.kind != "hidden" for x in form.fields):
                continue
            values = self._form_values(fi, form)
            orig = self._form_original_values(fi, form)
            if any(values.get(k, "") != orig.get(k, "")
                   for k in set(values) | set(orig)):
                changed.append((fi, form, values))
        if not changed:
            messagebox.showinfo("Nada a salvar", "Você não alterou nada.")
            return
        problem = self._validate_wifi(changed)
        if problem:
            messagebox.showwarning("Valor inválido", problem)
            return
        extra = "" if self.modem.profile.verified else (
            "\n\n⚠ Este modelo é EXPERIMENTAL e nunca foi testado. Continue só se souber o que está fazendo.")
        n_form = f" ({len(changed)} formulário(s))" if len(changed) > 1 else ""
        if not messagebox.askyesno("Confirmar", "Enviar estas alterações ao modem?\n\n"
                                   + self._diff_text(changed) + "\n\n"
                                   "Mudanças de Wi-Fi podem derrubar sua conexão atual." + extra + n_form):
            return
        backups, backup_failed = [], False
        for fi, _form, _values in changed:
            b = self.save_backup(fi)
            if b is None:
                backup_failed = True
            else:
                backups.append(b)
        if backups:
            self.status.set(f"Enviando... (backup: {backups[0].name})"
                            + ("; backup não gravado em outro formulário" if backup_failed else ""))
        elif backup_failed:
            self.status.set("Enviando... (backup não gravado)")
        else:
            self.status.set("Enviando...")
        modem, page, total = self.modem, self.page, len(changed)

        def work():
            sent = 0
            for fi, form, values in changed:
                try:
                    modem.submit(page, form, values)
                except Exception as e:  # noqa: BLE001
                    raise RuntimeError(
                        f"Falha no formulário {fi + 1} de {total}: {e}. "
                        f"{sent} formulário(s) já enviado(s) ao modem.") from e
                sent += 1
            return sent

        def done(_r, err):
            if err:
                self.status.set("Erro ao salvar.")
                logger.error("Erro ao salvar %s: %s", page, err)
                messagebox.showerror("Erro", str(err))
            else:
                # Histórico: só os NOMES dos campos alterados, nunca os
                # valores (a senha poderia estar entre eles).
                names = []
                for _fi, form, values in changed:
                    orig = self._form_original_values(_fi, form)
                    for k in set(values) | set(orig):
                        if values.get(k, "") != orig.get(k, ""):
                            kind = next((f.kind for f in form.fields if f.name == k), "")
                            names.append("senha" if kind == "password" else k)
                log_event("Salvar alterações",
                          f"Página {page}: {', '.join(sorted(set(names))) or 'sem campos'}")
                self.status.set("Alterações enviadas.")
                messagebox.showinfo("Pronto", "Alterações enviadas ao modem.")
                self.load_selected()
        self.run(work, done)

    def dump(self):
        folder = filedialog.askdirectory(title="Onde salvar as páginas?")
        if not folder:
            return
        out = Path(folder)
        if any(out.glob("*.html")) and not messagebox.askyesno(
                "Pasta com arquivos", "Esta pasta já tem arquivos .html que podem ser "
                "sobrescritos. Continuar?"):
            return
        modem = self.modem
        pages = list(modem.pages.items())
        self.status.set("Exportando páginas...")

        def progress(msg):
            self._job_queue.put((lambda _r, _e, m=msg: self.status.set(m), None, None))

        def work():
            used, n, failed = set(), 0, []
            for i, (name, page) in enumerate(pages, 1):
                progress(f"Exportando {i}/{len(pages)}: {name}")
                try:
                    html = sanitize_html(modem.get(page))
                    stem = Path(page.split("?")[0]).stem
                    fname, k = stem + ".html", 2
                    while fname in used:
                        fname, k = f"{stem}-{k}.html", k + 1
                    used.add(fname)
                    (out / fname).write_text(html, encoding="utf-8")
                    n += 1
                except Exception as e:  # noqa: BLE001
                    logger.warning("Falha ao exportar %s: %s", name, e)
                    failed.append(name)
            return n, failed

        def done(res, err):
            if err:
                logger.error("Erro ao exportar HTML: %s", err)
                messagebox.showerror("Erro", str(err))
                return
            n, failed = res
            self.status.set(f"{n} páginas salvas (senhas removidas).")
            msg = (f"{n} páginas salvas em {folder}.\n"
                   "Senhas e números de série foram removidos.")
            if failed:
                msg += f"\n\nNão foi possível exportar {len(failed)}: " + ", ".join(failed[:8])
            messagebox.showinfo("Pronto", msg)
        self.run(work, done)


def _run_schedules_once_cli():
    """Modo --run-schedules-once: executa os agendamentos devidos e sai,
    sem abrir janela. É o que o Agendador do Windows roda a cada 15 min.

    Usa o perfil salvo nas configurações (load_settings) e a senha da
    variável de ambiente CONFIGURADOR_MODEM_PASSWORD. Sem perfil salvo
    ou sem senha, não há como conectar: avisa e sai com 0.
    """
    from schedule import run_schedules_once

    settings = load_settings()
    prof = next((p for p in load_profiles() if p.id == settings.get("profile")), None)
    if prof is None:
        print("Sem perfil salvo: abra o programa e conecte-se uma vez antes "
              "de usar o agendamento com o programa fechado.")
        return 0
    host = settings.get("host", prof.host)
    user = settings.get("user", prof.user)
    password = os.environ.get("CONFIGURADOR_MODEM_PASSWORD", "")
    return run_schedules_once(prof, host, user, password,
                              state_path=scheduler_state_path())


def toggle_theme(app):
    """Alterna claro/escuro na hora e guarda a escolha em config.json."""
    dark = not ui_style.is_dark()
    ui_style.set_theme(app, dark)
    app.btn_theme.config(text="Modo claro" if dark else "Modo escuro")
    data = load_settings()
    data["theme"] = "dark" if dark else "light"
    save_settings(data)


class AboutWindow(tk.Toplevel):
    """Janela "Sobre": o que é o programa, versão e créditos."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Sobre o Configurador do Modem")
        self.resizable(False, False)
        ui_style.apply_style(self)
        ui_style.make_header(self, "Configurador do Modem",
                             f"Versão {__version__}")
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Configurador Gráfico do Modem",
                  style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="Feito com Python + Tkinter").pack(anchor="w", pady=(2, 10))
        ttk.Label(body, text="O que ele faz:", style="Section.TLabel").pack(anchor="w")
        for item in ("Configura o modem sem abrir o navegador",
                     "Mostra o QR Code do Wi-Fi para o celular",
                     "Lista os aparelhos conectados na rede",
                     "Procura o modem sozinho na rede",
                     "Faz backup antes de cada alteração"):
            ttk.Label(body, text=f"  •  {item}").pack(anchor="w")
        ttk.Label(body, text="Desenvolvido por Paulo Sérgio dos Santos Fontes e Muse IA",
                  style="Muted.TLabel", wraplength=420, justify="left").pack(
                      anchor="w", pady=(12, 4))
        ttk.Label(body, text="Use somente na sua própria rede.",
                  style="Muted.TLabel").pack(anchor="w")
        ttk.Button(body, text="Fechar", command=self.destroy,
                   style="Accent.TButton").pack(anchor="e", pady=(12, 0))


def show_about(parent):
    """Abre a janela "Sobre"."""
    AboutWindow(parent)


def main():
    setup_logging()
    cfg = load_settings()
    # Tema salvo: "theme" ("dark"/"light") é a chave do ui_style 1.8.0
    # e do toggle_theme; "tema" ("escuro"/"claro") é da versão enviada.
    theme = cfg.get("theme")
    if theme not in ("dark", "light") and cfg.get("tema") in ("escuro", "claro"):
        theme = "dark" if cfg.get("tema") == "escuro" else "light"
    if theme in ("dark", "light"):
        ui_style.set_theme_name(theme)
    if "--run-schedules-once" in sys.argv:
        sys.exit(_run_schedules_once_cli())
    App().mainloop()


if __name__ == "__main__":
    main()
