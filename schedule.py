"""Agendamentos: desligar/ligar o Wi-Fi e reiniciar o modem em horários.

Os agendamentos ficam em agendamentos.json na pasta de dados do usuário
(profiles.user_data_dir()). O Scheduler roda numa thread e só age se
houver um modem conectado no app — ele nunca conecta sozinho e nunca
abre janela. O programa precisa estar aberto na hora agendada: se o
modem não estiver conectado na hora, o agendamento tenta de novo a cada
minuto por até 15 minutos e depois desiste até o próximo dia.
"""
import json
import logging
import re
import subprocess
import sys
import threading
import tkinter as tk
from datetime import date as ddate
from datetime import datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import ui_style
from modem import ModemError

logger = logging.getLogger(__name__)


def _spin_ok(value, lo, hi):
    """Rejeita já na digitação valores fora da faixa (vazio é permitido)."""
    if value == "":
        return True
    if not value.isdigit():
        return False
    return lo <= int(value) <= hi

KINDS = {"wifi_off": "Desligar o Wi-Fi", "wifi_on": "Ligar o Wi-Fi",
         "reboot": "Reiniciar o modem",
         "block": "Bloquear um aparelho", "unblock": "Desbloquear um aparelho"}
MAC_KINDS = ("block", "unblock")
_MAC_OK = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")
DAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
_GRACE = timedelta(minutes=15)  # tolerância se o programa abriu pouco depois da hora


def schedules_path():
    from profiles import user_data_dir

    return Path(user_data_dir()) / "agendamentos.json"


def scheduler_state_path():
    """Onde ficam as datas em que cada agendamento já disparou.

    Sem isso, o runner (processo novo a cada 15 min) não saberia que
    já disparou hoje e executaria de novo dentro da tolerância.
    """
    from profiles import user_data_dir

    return Path(user_data_dir()) / "agendamentos_estado.json"


def _windows_task_bat_path():
    from profiles import user_data_dir

    return Path(user_data_dir()) / "agendar.bat"


def _windows_task_command():
    """Comando que o Agendador do Windows deve rodar.

    Com o .exe empacotado, o próprio executável aceita
    --run-schedules-once; rodando do código, é python + app.py.
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --run-schedules-once'
    return f'"{sys.executable}" "{Path(__file__).parent / "app.py"}" --run-schedules-once'


def validate_schedule(data):
    """Devolve o agendamento limpo, ou None se for inválido."""
    if not isinstance(data, dict):
        return None
    kind = data.get("kind")
    if kind not in KINDS:
        return None
    try:
        hour = int(data.get("hour"))
        minute = int(data.get("minute"))
    except (TypeError, ValueError):
        return None
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None
    days = data.get("days")
    if not isinstance(days, list):
        return None
    try:
        days = sorted({int(d) for d in days if 0 <= int(d) <= 6})
    except (TypeError, ValueError):
        return None
    if not days:
        return None
    mac = ""
    if kind in MAC_KINDS:
        mac = str(data.get("mac", "")).strip().upper().replace("-", ":")
        if not _MAC_OK.match(mac):
            return None
    sched_id = str(data.get("id") or
                   f"{kind}-{mac.replace(':', '') + '-' if mac else ''}{hour:02d}{minute:02d}-{''.join(map(str, days))}")
    out = {"id": sched_id, "kind": kind, "hour": hour, "minute": minute,
           "days": days, "enabled": bool(data.get("enabled", True))}
    if mac:
        out["mac"] = mac
    return out


def load_schedules(path=None):
    path = Path(path) if path else schedules_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [s for s in (validate_schedule(i) for i in data) if s is not None]


def save_schedules(items, path=None):
    path = Path(path) if path else schedules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = [s for s in (validate_schedule(i) for i in items) if s is not None]
    path.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return clean


def next_run(sched, now=None):
    """Próxima data/hora deste agendamento depois de `now` (ou None,
    se não tiver dia marcado)."""
    now = now or datetime.now()
    if not sched.get("days"):
        return None
    target = dtime(sched["hour"], sched["minute"])
    for delta in range(8):
        day = now + timedelta(days=delta)
        if day.weekday() not in sched["days"]:
            continue
        cand = datetime.combine(day.date(), target)
        if cand > now:
            return cand
    return None


class Scheduler:
    """Verifica os agendamentos a cada `interval` segundos e executa os
    que chegaram a hora — só se get_modem() devolver um modem conectado.

    on_event(sched, ok, message) é chamado da thread do agendador (não
    toque a interface direto nele; enfileire para o loop principal).
    """

    def __init__(self, get_modem, on_event=None, interval=60, state_path=None):
        self._get_modem = get_modem
        self._on_event = on_event
        self._interval = interval
        self._stop = threading.Event()
        # state_path: onde guardar as datas de disparo (scheduler_state_path()).
        # Sem ele, o estado vive só na memória — suficiente com o programa
        # aberto, mas o runner (processo novo a cada 15 min) precisa dele
        # para não disparar duas vezes no mesmo dia.
        self._state_path = Path(state_path) if state_path else None
        self._fired = self._load_state()  # id do agendamento -> data em que já disparou
        self._thread = None

    def _load_state(self):
        if not self._state_path:
            return {}
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        out = {}
        for sched_id, day in data.items():
            try:
                out[str(sched_id)] = ddate.fromisoformat(str(day))
            except ValueError:
                continue
        return out

    def _save_state(self):
        if not self._state_path:
            return
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(
                json.dumps({k: v.isoformat() for k, v in self._fired.items()},
                           ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as e:
            logger.warning("Não foi possível gravar o estado do agendador: %s", e)

    def _event(self, sched, ok, message):
        if self._on_event:
            try:
                self._on_event(sched, ok, message)
            except Exception:  # noqa: BLE001
                logger.exception("Erro no callback do agendador")

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def due_now(self, now=None):
        """Agendamentos devidos agora (sem executar nada)."""
        now = now or datetime.now()
        return [s for s in load_schedules() if self._due(s, now)]

    def _due(self, sched, now):
        """True se o agendamento deve disparar agora: a hora de hoje já
        passou (até 15 min de tolerância) e ainda não disparou hoje."""
        if not sched.get("enabled") or not sched.get("days"):
            return False
        if now.weekday() not in sched["days"]:
            return False
        today = datetime.combine(now.date(), dtime(sched["hour"], sched["minute"]))
        if not timedelta(0) <= now - today <= _GRACE:
            return False
        return self._fired.get(sched["id"]) != now.date()

    @staticmethod
    def _run_action(sched, modem):
        kind = sched["kind"]
        if kind == "wifi_off":
            modem.set_wifi_enabled(False)
        elif kind == "wifi_on":
            modem.set_wifi_enabled(True)
        elif kind == "reboot":
            modem.reboot()
        elif kind == "block":
            modem.block_device(sched["mac"])
        elif kind == "unblock":
            modem.unblock_device(sched["mac"])
        else:
            raise ModemError(f"Agendamento desconhecido: {kind!r}.")

    def _check(self, now=None):
        now = now or datetime.now()
        for sched in load_schedules():
            if not self._due(sched, now):
                continue
            label = f"{KINDS[sched['kind']]}{' ' + sched['mac'] if sched.get('mac') else ''} às {sched['hour']:02d}:{sched['minute']:02d}"
            modem = self._get_modem()
            if modem is None:
                # Sem modem: não marca como disparado; tenta de novo na
                # próxima verificação, dentro da tolerância de 15 min.
                msg = (f"Agendamento '{label}': sem modem conectado; "
                       "tentando de novo na próxima verificação.")
                logger.info(msg)
                self._event(sched, False, msg)
                continue
            self._fired[sched["id"]] = now.date()
            self._save_state()
            try:
                self._run_action(sched, modem)
            except ModemError as e:
                msg = f"Agendamento '{label}' falhou: {e}"
                logger.warning(msg)
                self._event(sched, False, msg)
            else:
                msg = f"Agendamento executado: {label}."
                logger.info(msg)
                self._event(sched, True, msg)

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._check()
            except Exception:  # noqa: BLE001
                logger.exception("Erro na verificação do agendador")
            self._stop.wait(self._interval)


def run_schedules_once(profile, host, user, password, make_modem_fn=None,
                       now=None, state_path=None, on_event=None):
    """Executa os agendamentos devidos agora, sem janela. Retorna 0 sempre.

    É o que o modo `--run-schedules-once` (Agendador do Windows) chama.
    Só conecta no modem se houver agendamento devido — sem nada devido,
    nem tenta conectar. Sem senha, não há como conectar: avisa no log
    e sai sem fazer nada. `make_modem_fn(host, profile)` é injetável
    nos testes; sem ele, usa modem.make_modem.
    """
    if on_event is None:
        def on_event(_sched, _ok, message):
            try:
                from history_log import log_event

                log_event("Agendamento", message)
            except Exception:  # noqa: BLE001
                logger.info("Agendamento: %s", message)
    now = now or datetime.now()
    checker = Scheduler(lambda: None, state_path=state_path)
    if not checker.due_now(now):
        return 0
    if not password:
        msg = ("Agendamento devido, mas sem senha do modem: defina "
               "CONFIGURADOR_MODEM_PASSWORD ou reinstale a tarefa do "
               "Agendador do Windows informando a senha.")
        logger.warning(msg)
        on_event(None, False, msg)
        return 0
    if make_modem_fn is None:
        from modem import make_modem as make_modem_fn
    modem = None
    try:
        modem = make_modem_fn(host, profile)
        modem.login(user, password)
    except Exception as e:  # noqa: BLE001
        msg = f"Agendamento devido, mas não consegui conectar no modem: {e}"
        logger.warning(msg)
        on_event(None, False, msg)
        return 0
    try:
        Scheduler(lambda: modem, on_event=on_event,
                  state_path=state_path)._check(now)
    finally:
        try:
            modem.logout()
        except Exception:  # noqa: BLE001
            pass
    return 0


# ---------- Agendador do Windows (só Windows) ----------
def install_windows_task(password):
    """Cria a tarefa "ConfiguradorModem" no Agendador do Windows.

    A tarefa roda agendar.bat a cada 15 min. O .bat guarda a senha do
    modem em texto legível — por isso a janela avisa com todas as
    letras antes de criar. Retorna (ok, mensagem).
    Só funciona no Windows; em outros sistemas, retorna erro claro.
    """
    if sys.platform != "win32":
        return False, "O Agendador do Windows só existe no Windows."
    if not password or '"' in password or "\n" in password or "\r" in password:
        return False, "Senha inválida para guardar no .bat (não use aspas)."
    bat = _windows_task_bat_path()
    try:
        bat.parent.mkdir(parents=True, exist_ok=True)
        # % vira %% no .bat, senão o cmd tenta expandir como variável.
        safe = password.replace("%", "%%")
        bat.write_text(
            "@echo off\n"
            "REM ============================================================\n"
            "REM AVISO: a senha do modem fica guardada NESTE arquivo, em\n"
            "REM texto legivel. So use no seu computador pessoal. Se vender\n"
            "REM ou doar o computador, apague este arquivo e remova a tarefa\n"
            "REM \"ConfiguradorModem\" do Agendador do Windows.\n"
            "REM ============================================================\n"
            f'set "CONFIGURADOR_MODEM_PASSWORD={safe}"\n'
            f"{_windows_task_command()}\n",
            encoding="utf-8")
    except OSError as e:
        return False, f"Não consegui gravar {bat}: {e}"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["schtasks", "/create", "/tn", "ConfiguradorModem",
         "/tr", f'"{bat}"', "/sc", "minute", "/mo", "15", "/f"],
        capture_output=True, text=True, errors="replace", creationflags=flags)
    if res.returncode != 0:
        out = (res.stdout + res.stderr).strip()
        return False, f"Não consegui criar a tarefa: {out or 'erro desconhecido'}"
    return True, ("Tarefa criada: o Windows vai rodar os agendamentos a cada "
                  "15 min, mesmo com o programa fechado.\n\n"
                  "A senha do modem ficou guardada em texto legível no arquivo "
                  f"{bat}. Só vale no seu computador pessoal.")


def remove_windows_task():
    """Remove a tarefa "ConfiguradorModem" e o .bat. Retorna (ok, mensagem)."""
    if sys.platform != "win32":
        return False, "O Agendador do Windows só existe no Windows."
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["schtasks", "/delete", "/tn", "ConfiguradorModem", "/f"],
        capture_output=True, text=True, errors="replace", creationflags=flags)
    try:
        _windows_task_bat_path().unlink(missing_ok=True)
    except OSError:
        pass
    if res.returncode != 0:
        return False, "Não encontrei a tarefa 'ConfiguradorModem' para remover."
    return True, "Tarefa removida. Os agendamentos só voltam a funcionar com o programa aberto."


class ScheduleWindow(tk.Toplevel):
    """Janela para criar, editar e excluir agendamentos.

    O agendador lê o arquivo a cada verificação, então salvar aqui já
    vale — não é preciso reiniciar nada.
    """

    def __init__(self, master):
        super().__init__(master)
        self.title("Agendar Wi-Fi, reinício e bloqueio de aparelhos")
        self.geometry("640x520")
        ui_style.apply_style(self)
        self._items = load_schedules()
        self._editing = None  # índice do agendamento em edição, ou None

        cols = ("acao", "horario", "dias", "ativo")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=8)
        for c, t, w in (("acao", "O que fazer", 200), ("horario", "Horário", 80),
                        ("dias", "Dias", 220), ("ativo", "Ativo", 60)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._load_selected())

        form = ttk.LabelFrame(self, text="Agendamento", padding=8, style="Card.TLabelframe")
        form.pack(fill="x", padx=8, pady=4)
        ttk.Label(form, text="O que fazer").grid(row=0, column=0, sticky="w")
        self.kind = tk.StringVar(value="wifi_off")
        cb = ttk.Combobox(form, textvariable=self.kind, state="readonly", width=24,
                          values=[KINDS[k] for k in KINDS])
        cb.current(0)
        cb.grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(form, text="Horário").grid(row=0, column=2, sticky="w")
        self.hour = tk.StringVar(value="22")
        self.minute = tk.StringVar(value="00")
        vcmd_h = (self.register(lambda v: _spin_ok(v, 0, 23)), "%P")
        vcmd_m = (self.register(lambda v: _spin_ok(v, 0, 59)), "%P")
        ttk.Spinbox(form, from_=0, to=23, width=3, format="%02.0f", textvariable=self.hour,
                    wrap=True, validate="key", validatecommand=vcmd_h).grid(row=0, column=3, padx=2)
        ttk.Label(form, text=":").grid(row=0, column=4)
        ttk.Spinbox(form, from_=0, to=59, width=3, format="%02.0f", textvariable=self.minute,
                    wrap=True, validate="key", validatecommand=vcmd_m).grid(row=0, column=5, padx=2)
        ttk.Label(form, text="Dias").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.day_vars = [tk.BooleanVar(value=True) for _ in DAYS]
        days_row = ttk.Frame(form)
        days_row.grid(row=1, column=1, columnspan=5, sticky="w", pady=(6, 0))
        for name, var in zip(DAYS, self.day_vars):
            ttk.Checkbutton(days_row, text=name, variable=var).pack(side="left")
        self.enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(form, text="Ativo", variable=self.enabled).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.mac = tk.StringVar()
        self.mac_label = ttk.Label(form, text="Aparelho")
        self.mac_cb = ttk.Combobox(form, textvariable=self.mac, width=38, values=self._known_devices())
        self.mac_label.grid(row=3, column=0, sticky="w", pady=(6, 0))
        self.mac_cb.grid(row=3, column=1, columnspan=5, sticky="w", pady=(6, 0), padx=(4, 0))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._toggle_mac())
        self._toggle_mac()

        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Salvar agendamento", command=self._save,
                   style="Accent.TButton").pack(side="left")
        ttk.Button(bar, text="Novo", command=self._clear_form).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Excluir", command=self._delete).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Fechar", command=self.destroy).pack(side="right")
        if sys.platform == "win32":
            # Agendamento com o programa fechado: cria uma tarefa no
            # Agendador do Windows que roda a cada 15 min.
            win = ttk.Frame(self, padding=(8, 0, 8, 4))
            win.pack(fill="x")
            ttk.Button(win, text="Instalar no Agendador do Windows",
                       command=self._install_windows_task).pack(side="left")
            ttk.Button(win, text="Remover do Agendador do Windows",
                       command=self._remove_windows_task).pack(side="left", padx=(6, 0))
            note = ("O programa precisa estar aberto na hora agendada (tenta de novo "
                    "por 15 min sem modem) — ou instale no Agendador do Windows "
                    "para funcionar com o programa fechado. Desligar o Wi-Fi "
                    "não desliga o modem.")
        else:
            note = ("O programa precisa estar aberto na hora agendada (tenta de novo "
                    "por 15 min sem modem). Desligar o Wi-Fi não desliga o modem.")
        ttk.Label(self, foreground="#666", wraplength=600, text=note).pack(padx=8, pady=(0, 8))
        self._refresh()

    # ---------- Agendador do Windows ----------
    def _install_windows_task(self):
        """Pede a senha do modem e cria a tarefa agendada.

        A senha fica guardada num .bat, em texto legível — a janela
        avisa isso com todas as letras antes de criar.
        """
        if not messagebox.askyesno(
                "Instalar no Agendador do Windows",
                "O Windows vai rodar os agendamentos a cada 15 min, mesmo "
                "com o programa fechado.\n\n"
                "ATENÇÃO: a senha do modem fica guardada num arquivo .bat, "
                "em texto legível. Só faça isso no seu computador pessoal. "
                "Se vender ou doar o computador, remova a tarefa e apague o arquivo.\n\n"
                "Continuar?"):
            return
        password = simpledialog.askstring(
            "Senha do modem", "Digite a senha de acesso do modem:",
            show="*", parent=self)
        if password is None:  # cancelou
            return
        if not password:
            messagebox.showwarning("Senha vazia", "Digite a senha do modem.")
            return
        ok, msg = install_windows_task(password)
        if ok:
            messagebox.showinfo("Pronto", msg)
        else:
            messagebox.showerror("Não consegui instalar", msg)

    def _remove_windows_task(self):
        ok, msg = remove_windows_task()
        if ok:
            messagebox.showinfo("Pronto", msg)
        else:
            messagebox.showwarning("Não consegui remover", msg)

    # ---------- aparelho (bloqueio/desbloqueio) ----------
    @staticmethod
    def _known_devices():
        """'Apelido — MAC' dos aparelhos que o scanner já viu."""
        try:
            import devices  # noqa: PLC0415
            hist = devices.load_history()
        except Exception:  # noqa: BLE001
            return []
        return [f"{v.get('apelido') or 'sem apelido'} — {mac}" for mac, v in hist.items()]

    def _toggle_mac(self):
        kind = next((k for k, v in KINDS.items() if v == self.kind.get()), "")
        show = kind in MAC_KINDS
        for w in (self.mac_label, self.mac_cb):
            (w.grid if show else w.grid_remove)()

    def _mac_value(self):
        m = re.search(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", self.mac.get())
        return m.group(0) if m else ""

    # ---------- lista ----------
    def _refresh(self):
        self.tree.delete(*self.tree.get_children())
        for item in self._items:
            days = ", ".join(DAYS[d] for d in item["days"])
            self.tree.insert("", "end", values=(
                KINDS[item["kind"]] + (f" ({item['mac']})" if item.get("mac") else ""),
                f"{item['hour']:02d}:{item['minute']:02d}",
                days, "sim" if item["enabled"] else "não"))

    def _load_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        self._editing = idx
        item = self._items[idx]
        self.kind.set(KINDS[item["kind"]])
        self.hour.set(f"{item['hour']:02d}")
        self.minute.set(f"{item['minute']:02d}")
        for var, d in zip(self.day_vars, range(7)):
            var.set(d in item["days"])
        self.enabled.set(item["enabled"])
        self.mac.set(item.get("mac", ""))
        self._toggle_mac()

    def _clear_form(self):
        self._editing = None
        self.tree.selection_remove(self.tree.selection())
        self.kind.set(KINDS["wifi_off"])
        self.hour.set("22")
        self.minute.set("00")
        for var in self.day_vars:
            var.set(True)
        self.enabled.set(True)
        self.mac.set("")
        self._toggle_mac()

    # ---------- salvar / excluir ----------
    def _save(self):
        kind = next((k for k, v in KINDS.items() if v == self.kind.get()), None)
        if kind is None:
            messagebox.showwarning("Dados inválidos", "Escolha o que o agendamento deve fazer.")
            return
        try:
            hour, minute = int(self.hour.get()), int(self.minute.get())
            assert 0 <= hour <= 23 and 0 <= minute <= 59
        except (ValueError, AssertionError):
            messagebox.showwarning("Horário inválido", "Use hora de 0 a 23 e minuto de 0 a 59.")
            return
        days = [d for d, var in enumerate(self.day_vars) if var.get()]
        if not days:
            messagebox.showwarning("Dias inválidos", "Marque pelo menos um dia da semana.")
            return
        if kind in MAC_KINDS and not self._mac_value():
            messagebox.showwarning("Aparelho", "Escolha um aparelho da lista ou digite o MAC "
                                   "(ex.: AA:BB:CC:DD:EE:FF).")
            return
        item = validate_schedule({"kind": kind, "hour": hour, "minute": minute,
                                  "days": days, "enabled": self.enabled.get(),
                                  "mac": self._mac_value()})
        if item is None:  # não deve acontecer após as validações acima
            messagebox.showwarning("Dados inválidos", "Não foi possível salvar este agendamento.")
            return
        for i, other in enumerate(self._items):
            if i != self._editing and (other["kind"], other["hour"], other["minute"],
                                       other["days"], other.get("mac", "")) == (
                    kind, hour, minute, days, item.get("mac", "")):
                messagebox.showwarning("Já existe", "Já existe um agendamento igual a este.")
                return
        if self._editing is not None:
            item["id"] = self._items[self._editing]["id"]
            self._items[self._editing] = item
        else:
            self._items.append(item)
        save_schedules(self._items)
        self._refresh()
        self._clear_form()
        messagebox.showinfo("Pronto", "Agendamento salvo. Lembre-se: o programa "
                                      "precisa estar aberto na hora agendada.")

    def _delete(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Nada selecionado", "Escolha um agendamento na lista.")
            return
        idx = self.tree.index(sel[0])
        item = self._items[idx]
        if not messagebox.askyesno("Excluir", f"Excluir o agendamento "
                                  f"'{KINDS[item['kind']]}{' ' + item['mac'] if item.get('mac') else ''} às {item['hour']:02d}:{item['minute']:02d}'?"):
            return
        del self._items[idx]
        save_schedules(self._items)
        self._refresh()
        self._clear_form()
