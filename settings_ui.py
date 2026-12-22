"""Tela de Configurações gerais (abas): aparência, alertas, rede, segurança, dados, atualização, sobre."""
import os
import tkinter as tk
from tkinter import messagebox, ttk

import credits
import oui
import ui_style
from settings_store import load_settings, remove_settings, save_settings

try:
    import device_alerts
except ImportError:  # sem o módulo, a aba de alertas só avisa
    device_alerts = None  # type: ignore[assignment]

#: Valores padrão das opções desta tela (também usados por "Restaurar padrões").
DEFAULTS = {
    "scanner_auto_segundos": 60,
    "backups_manter": 100,
    "confirmar_antes_de_salvar": True,
    "verificar_atualizacao_ao_abrir": False,
}
#: Chaves que "Restaurar padrões" apaga (conexões salvas e histórico ficam).
RESET_KEYS = ("theme", "tema", "fonte", "alertas_novo_aparelho", *DEFAULTS)


def clamp(value, lo, hi, default):
    """Inteiro dentro de [lo, hi]; texto inválido volta ao padrão."""
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError, tk.TclError):
        return default


def get_option(name, cfg=None):
    """Valor de uma opção desta tela, com o padrão se não estiver salva."""
    cfg = load_settings() if cfg is None else cfg
    return cfg.get(name, DEFAULTS[name])


def _open_path(path):
    try:
        os.startfile(path)  # noqa: S606 (Windows)
    except (AttributeError, OSError):
        messagebox.showinfo("Pasta", str(path))


class SettingsWindow(tk.Toplevel):
    def __init__(self, master, app, version="", log_path=None, data_dir=None, backups_dir=None):
        super().__init__(master)
        self.app, self.version = app, version
        self._log_path, self._data_dir, self._backups_dir = log_path, data_dir, backups_dir
        self.title("Configurações")
        self.resizable(False, False)
        ui_style.apply_style(self)
        self.transient(master)
        cfg = load_settings()
        self.cfg = cfg

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        for build, title in ((self._tab_appearance, "Aparência"), (self._tab_alerts, "Alertas"),
                             (self._tab_network, "Rede"), (self._tab_safety, "Segurança e backups"),
                             (self._tab_update, "Atualização"), (self._tab_about, "Sobre")):
            frame = ttk.Frame(nb, padding=16, style="White.TFrame")
            nb.add(frame, text=title)
            build(frame, cfg)

        bar = ttk.Frame(self, padding=(10, 4, 10, 10))
        bar.pack(fill="x")
        ttk.Button(bar, text="Restaurar padrões", command=self.reset_defaults).pack(side="left")
        ttk.Button(bar, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Salvar", command=self.apply, style="Accent.TButton").pack(side="right", padx=6)

    # ---------- abas ----------
    def _row(self, f, r, text, widget, col=1):
        ttk.Label(f, text=text, style="White.TLabel").grid(row=r, column=0, sticky="w", pady=4)
        widget.grid(row=r, column=col, sticky="w", padx=8, pady=4)

    def _tab_appearance(self, f, cfg):
        self.dark = tk.BooleanVar(value=cfg.get("theme") == "dark" or cfg.get("tema") == "escuro")
        self.size = tk.IntVar(value=clamp(cfg.get("fonte", 10), 8, 16, 10))
        ttk.Checkbutton(f, text="Tema escuro", variable=self.dark, style="White.TCheckbutton").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self._row(f, 1, "Tamanho da letra (8 a 16)", ttk.Spinbox(f, from_=8, to=16, width=5, textvariable=self.size))
        ttk.Label(f, text="Aplicado na hora ao salvar.", style="WhiteMuted.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _tab_alerts(self, f, cfg):
        if device_alerts is None:
            ttk.Label(f, text="Alerta de aparelho novo indisponível (módulo ausente).",
                      style="WhiteMuted.TLabel").pack()
            self.alert_vars = None
            return
        a = device_alerts.normalize_cfg(cfg.get("alertas_novo_aparelho"))
        self.alert_vars = {
            "enabled": tk.BooleanVar(value=a["enabled"]),
            "interval_minutes": tk.IntVar(value=a["interval_minutes"]),
            "repetir": tk.IntVar(value=a["repetir"]),
            "som": tk.StringVar(value=device_alerts.SOUND_NAMES[a["som"]]),
            "notificacao": tk.BooleanVar(value=a["notificacao"]),
        }
        v = self.alert_vars
        ttk.Checkbutton(f, text="Avisar quando um aparelho novo entrar na rede", variable=v["enabled"],
                        style="White.TCheckbutton").grid(row=0, column=0, columnspan=2, sticky="w")
        self._row(f, 1, "Verificar a cada (minutos)", ttk.Spinbox(f, from_=1, to=1440, width=6,
                                                                 textvariable=v["interval_minutes"]))
        self._row(f, 2, "Som do aviso", ttk.Combobox(f, textvariable=v["som"], state="readonly", width=18,
                                                    values=list(device_alerts.SOUND_NAMES.values())))
        self._row(f, 3, "Repetir o som (vezes)", ttk.Spinbox(f, from_=0, to=10, width=6, textvariable=v["repetir"]))
        ttk.Checkbutton(f, text="Também mostrar notificação do Windows", variable=v["notificacao"],
                        style="White.TCheckbutton").grid(row=4, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Button(f, text="Testar som", command=self._test_sound).grid(row=5, column=0, sticky="w", pady=(8, 0))

    def _sound_key(self):
        return next((k for k, n in device_alerts.SOUND_NAMES.items()
                     if n == self.alert_vars["som"].get()), "alarme")

    def _test_sound(self):
        device_alerts.alarm(device_alerts.SOUNDS[self._sound_key()])

    def _tab_network(self, f, cfg):
        self.auto_s = tk.IntVar(value=clamp(get_option("scanner_auto_segundos", cfg), 10, 3600, 60))
        self._row(f, 0, "Atualização automática dos aparelhos (segundos)",
                  ttk.Spinbox(f, from_=10, to=3600, width=6, textvariable=self.auto_s))
        ttk.Label(f, text="Vale para a opção \"Atualizar automaticamente\" da janela de aparelhos.",
                  style="WhiteMuted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.oui_label = ttk.Label(f, text=oui.status_text(), style="White.TLabel", wraplength=480, justify="left")
        self.oui_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(16, 4))
        self.oui_btn = ttk.Button(f, text="Atualizar fabricantes agora", command=self._update_oui)
        self.oui_btn.grid(row=3, column=0, sticky="w")

    def _tab_safety(self, f, cfg):
        self.confirm = tk.BooleanVar(value=bool(get_option("confirmar_antes_de_salvar", cfg)))
        self.keep = tk.IntVar(value=clamp(get_option("backups_manter", cfg), 0, 10000, 100))
        ttk.Checkbutton(f, text="Pedir confirmação (com o antes → depois) antes de enviar mudanças ao modem",
                        variable=self.confirm, style="White.TCheckbutton").grid(
            row=0, column=0, columnspan=3, sticky="w")
        self._row(f, 1, "Manter os últimos backups (0 = todos)",
                  ttk.Spinbox(f, from_=0, to=10000, width=7, textvariable=self.keep))
        ttk.Button(f, text="Abrir pasta de backups", command=self._open_backups).grid(
            row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Button(f, text="Limpar histórico de aparelhos", command=self._clear_devices).grid(
            row=2, column=1, sticky="w", padx=8, pady=(10, 0))
        ttk.Label(f, text="Senhas nunca são guardadas nos backups.", style="WhiteMuted.TLabel").grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))

    def _tab_update(self, f, cfg):
        import updater
        self.repo = tk.StringVar(value=cfg.get("repo_atualizacao") or updater.DEFAULT_REPO)
        self.auto_update = tk.BooleanVar(value=bool(get_option("verificar_atualizacao_ao_abrir", cfg)))
        self._row(f, 0, "Repositório no GitHub (usuario/repositorio)", ttk.Entry(f, textvariable=self.repo, width=38))
        ttk.Checkbutton(f, text="Verificar se há versão nova ao abrir o programa", variable=self.auto_update,
                        style="White.TCheckbutton").grid(row=1, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Button(f, text="Verificar agora", command=self._check_now).grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Label(f, text="Só consulta o GitHub quando você pede (ou se marcar a opção acima).",
                  style="WhiteMuted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _tab_about(self, f, cfg):
        ttk.Label(f, text=f"Configurador Gráfico do Modem {self.version}", style="WhiteSection.TLabel").grid(
            row=0, column=0, sticky="w")
        info = [("Pasta de dados", self._data_dir), ("Pasta de backups", self._backups_dir), ("Arquivo de log", self._log_path)]
        for i, (k, p) in enumerate(info, 1):
            ttk.Label(f, text=f"{k}: {p() if callable(p) else p}", style="WhiteMuted.TLabel",
                      wraplength=520, justify="left").grid(row=i, column=0, sticky="w", pady=2)
        ttk.Label(f, text=f"Desenvolvedor: {credits.DEVELOPER}\nTel.: {credits.PHONE}\n"
                          f"Pix para doação: {credits.PIX}", style="White.TLabel", justify="left").grid(
            row=4, column=0, sticky="w", pady=(10, 0))
        bar = ttk.Frame(f, style="White.TFrame")
        bar.grid(row=5, column=0, sticky="w", pady=(10, 0))
        ttk.Button(bar, text="Abrir pasta de dados", command=self._open_data).pack(side="left")
        ttk.Button(bar, text="Abrir log", command=self._open_log).pack(side="left", padx=6)

    # ---------- ações ----------
    def _update_oui(self):
        """Baixa a lista de fabricantes do IEEE (só quando você pede)."""
        self.oui_btn.config(state="disabled")
        self.oui_label.config(text="Baixando a lista de fabricantes...")

        def done(n, err):
            try:
                self.oui_btn.config(state="normal")
                self.oui_label.config(text=(f"Falha no download: {err}" if err else
                                            f"{n} fabricantes carregados. " + oui.status_text()))
            except tk.TclError:  # a janela foi fechada durante o download
                pass
        self.app.run(oui.update_from_ieee, done)

    def _open_backups(self):
        if self._backups_dir:
            _open_path(self._backups_dir())

    def _open_data(self):
        if self._data_dir:
            _open_path(self._data_dir())

    def _open_log(self):
        if self._log_path:
            _open_path(self._log_path())

    def _clear_devices(self):
        if not messagebox.askyesno("Limpar histórico", "Apagar o histórico de aparelhos (apelidos, "
                                   "'meus' e datas)? Todos voltarão a aparecer como novos.", parent=self):
            return
        import devices
        devices.save_history({})
        messagebox.showinfo("Limpar histórico", "Histórico de aparelhos apagado.", parent=self)

    def _check_now(self):
        self.app.check_update()

    def reset_defaults(self):
        if not messagebox.askyesno("Restaurar padrões", "Voltar todas as configurações desta tela ao padrão?\n"
                                   "Conexões salvas e históricos não são apagados.", parent=self):
            return
        remove_settings(RESET_KEYS)
        ui_style.set_theme(self.app, False, 10)
        self.app._start_device_watcher()
        self.destroy()
        messagebox.showinfo("Configurações", "Padrões restaurados.")

    def apply(self):
        data = load_settings()
        data["theme"] = "dark" if self.dark.get() else "light"
        data["fonte"] = clamp(self.size.get(), 8, 16, 10)
        if self.alert_vars is not None:
            v = self.alert_vars
            data["alertas_novo_aparelho"] = {
                "enabled": bool(v["enabled"].get()),
                "interval_minutes": clamp(v["interval_minutes"].get(), 1, 1440, 10),
                "repetir": clamp(v["repetir"].get(), 0, 10, 4),
                "som": self._sound_key(), "notificacao": bool(v["notificacao"].get())}
        data["scanner_auto_segundos"] = clamp(self.auto_s.get(), 10, 3600, 60)
        data["confirmar_antes_de_salvar"] = bool(self.confirm.get())
        data["backups_manter"] = clamp(self.keep.get(), 0, 10000, 100)
        import updater
        repo = self.repo.get().strip()
        if repo and not updater.valid_repo(repo):
            messagebox.showwarning("Repositório inválido", "Use o formato usuario/repositorio.", parent=self)
            return
        data["repo_atualizacao"] = repo or updater.DEFAULT_REPO
        data["verificar_atualizacao_ao_abrir"] = bool(self.auto_update.get())
        save_settings(data)
        ui_style.set_theme(self.app, self.dark.get(), data["fonte"])
        self.app._start_device_watcher()
        self.destroy()
        self.app.status.set("Configurações salvas.")

