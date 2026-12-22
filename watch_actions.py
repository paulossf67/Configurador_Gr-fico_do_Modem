"""Alerta de aparelho novo e monitor de conexão (métodos da janela principal).

Saiu do app.py para ele não passar de 1400 linhas. Os dois vigias rodam em
daemon threads e nunca tocam o Tkinter: o aviso volta pela fila de tarefas
(`_job_queue`) e é mostrado na thread da interface.
"""
import logging
import tkinter as tk
from tkinter import ttk

import conn_monitor
import devices
import netscan
import settings_store
import ui_style
from history_log import log_event
from netscan import NetworkWindow

try:
    import device_alerts
except ImportError:  # sem device_alerts, o alerta de aparelho novo avisa
    device_alerts = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


class WatchMixin:
    """Vigia de aparelhos novos, alarme e monitor de quedas da internet."""

    host: tk.StringVar  # definido no __init__ da janela principal

    # ---------- alerta de aparelho novo ----------
    def _alert_settings(self):
        """Configuração do alerta: {"enabled": True, "interval_minutes": 10}."""
        return device_alerts.normalize_cfg(settings_store.load_settings().get("alertas_novo_aparelho"))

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

    # ---------- monitor de conexão (quedas da internet) ----------
    def _conn_cfg(self):
        return conn_monitor.normalize_cfg(settings_store.load_settings().get(conn_monitor.SETTINGS_KEY))

    def _start_conn_monitor(self):
        """Inicia (ou reinicia) o monitor, se estiver ligado nas configurações."""
        self._stop_conn_monitor()
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        cfg = self._conn_cfg()
        if not cfg["enabled"]:
            return
        self._conn_mon = conn_monitor.ConnectivityMonitor(
            conn_monitor.user_path(), on_event=self._on_conn_event, interval=cfg["interval_seconds"])
        self._conn_mon.start()

    def _stop_conn_monitor(self):
        mon = getattr(self, "_conn_mon", None)
        if mon is not None:
            mon.stop()
            self._conn_mon = None

    def _set_conn_monitor(self, enabled):
        """Liga ou desliga o monitor e guarda a escolha."""
        cfg = self._conn_cfg()
        cfg["enabled"] = bool(enabled)
        settings_store.save_settings({conn_monitor.SETTINGS_KEY: cfg})
        self._start_conn_monitor()

    def _on_conn_event(self, kind, info):
        # Chamado da thread do monitor: só enfileira para a interface.
        self._job_queue.put((lambda _r, _e: self._show_conn_event(kind, info), None, None))

    def _show_conn_event(self, kind, info):
        start = info["start"].strftime("%d/%m %H:%M")
        if kind == "down":
            text = f"Internet fora do ar desde {start}."
            log_event("Queda de internet", text)
        else:
            text = (f"Internet voltou. Ficou fora {conn_monitor.human_duration(int((info['end'] - info['start']).total_seconds()))} "
                    f"(desde {start}).")
            log_event("Internet voltou", text)
        self.status.set(text)
        if self._conn_cfg()["notificacao"] and device_alerts is not None:
            device_alerts.notify("Conexão", text)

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
        if self._alarm_left <= 0 or (not open_ and self._alarm_left != self._alarm_total):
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
        except Exception:  # ignorar não pode travar o programa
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
