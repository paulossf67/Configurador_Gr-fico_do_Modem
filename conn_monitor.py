"""Monitor de conexão em segundo plano e histórico de quedas (sem Tkinter).

Uma daemon thread testa a internet de tempos em tempos. Quando todos os
destinos falham por algumas rodadas seguidas, registra uma queda; quando
a internet volta, fecha a queda com a duração. O histórico fica em
quedas.json (pasta de dados do usuário) e serve de prova para reclamar
com a operadora.

A thread NÃO toca em Tkinter: o callback ``on_event(tipo, info)`` roda na
thread do monitor; quem chama (o app.py) enfileira para a interface.
"""
import json
import logging
import threading
from datetime import datetime, timedelta

import net_tools
import profiles

logger = logging.getLogger(__name__)

SETTINGS_KEY = "monitor_conexao"
DEFAULTS = {"enabled": False, "interval_seconds": 15, "notificacao": True}
# Vários destinos: um que bloqueia ping (como o 1.1.1.1 em algumas redes) não pode
# passar por queda. Só conta como queda quando TODOS falham.
TARGETS = ("8.8.8.8", "1.1.1.1", "9.9.9.9")
FAILS_TO_DECLARE_DOWN = 3
MAX_KEPT = 500
_FMT = "%Y-%m-%dT%H:%M:%S"


def user_path():
    """Arquivo do histórico de quedas."""
    return profiles.user_data_dir() / "quedas.json"


def normalize_cfg(cfg):
    """Config do monitor com valores válidos (intervalo de 5 s a 10 min)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        interval = int(cfg.get("interval_seconds", DEFAULTS["interval_seconds"]))
    except (TypeError, ValueError):
        interval = DEFAULTS["interval_seconds"]
    return {"enabled": bool(cfg.get("enabled", DEFAULTS["enabled"])),
            "interval_seconds": max(5, min(600, interval)),
            "notificacao": bool(cfg.get("notificacao", DEFAULTS["notificacao"]))}


class OutageTracker:
    """Máquina de estados: recebe 'a internet respondeu?' e devolve quando cai/volta."""

    def __init__(self, fails_needed=FAILS_TO_DECLARE_DOWN):
        self.fails_needed = fails_needed
        self.down_since = None      # datetime do início da queda declarada
        self._first_fail = None
        self._fails = 0

    @property
    def is_down(self):
        return self.down_since is not None

    def feed(self, ok, now):
        """-> None | ("down", início) | ("up", início, fim)."""
        if ok:
            self._fails, self._first_fail = 0, None
            if self.down_since is not None:
                start, self.down_since = self.down_since, None
                return ("up", start, now)
            return None
        if self._first_fail is None:
            self._first_fail = now
        self._fails += 1
        if self.down_since is None and self._fails >= self.fails_needed:
            self.down_since = self._first_fail
            return ("down", self.down_since)
        return None


# ---------- histórico ----------
def load_outages(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [o for o in data if isinstance(o, dict) and o.get("start")] if isinstance(data, list) else []


def save_outages(path, outages):
    try:
        path.write_text(json.dumps(outages[-MAX_KEPT:], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        logger.warning("Não foi possível salvar %s", path)


def record_event(outages, event):
    """Aplica o evento do tracker ao histórico (lista de dicts) e devolve a mesma lista."""
    if event is None:
        return outages
    if event[0] == "down":
        outages.append({"start": event[1].strftime(_FMT), "end": None, "seconds": None})
    elif event[0] == "up":
        start = event[1].strftime(_FMT)
        for o in reversed(outages):
            if o.get("start") == start and o.get("end") is None:
                o["end"] = event[2].strftime(_FMT)
                o["seconds"] = max(0, int((event[2] - event[1]).total_seconds()))
                break
        else:
            outages.append({"start": start, "end": event[2].strftime(_FMT),
                            "seconds": max(0, int((event[2] - event[1]).total_seconds()))})
    return outages


def human_duration(seconds):
    if seconds is None:
        return "em andamento"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h} h {m} min" if h else f"{m} min {s} s" if m else f"{s} s"


def summarize(outages, days=7, now=None):
    """Resumo dos últimos `days` dias: (quantidade, segundos fora do ar)."""
    now = now or datetime.now()
    limit = now - timedelta(days=days)
    count = total = 0
    for o in outages:
        try:
            start = datetime.strptime(o["start"], _FMT)
        except (KeyError, ValueError):
            continue
        if start < limit:
            continue
        count += 1
        if o.get("seconds"):
            total += o["seconds"]
        elif o.get("end") is None:
            total += max(0, int((now - start).total_seconds()))
    return count, total


# ---------- vigia ----------
class ConnectivityMonitor:
    """Testa a internet a cada `interval` segundos numa daemon thread."""

    def __init__(self, path, on_event=None, interval=15, ping=None, targets=TARGETS,
                 clock=datetime.now):
        self.path = path
        self.on_event = on_event
        self.interval = interval
        self._ping = ping or net_tools.ping_ms
        self.targets = targets
        self._clock = clock
        self._stop = threading.Event()
        self._thread = None
        self.tracker = OutageTracker()

    def probe(self):
        """True se algum destino respondeu."""
        return any(self._ping(t) is not None for t in self.targets)

    def step(self):
        """Uma rodada: testa, atualiza o histórico e avisa. Devolve o evento (ou None)."""
        event = self.tracker.feed(self.probe(), self._clock())
        if event is not None:
            save_outages(self.path, record_event(load_outages(self.path), event))
            if self.on_event is not None:
                try:
                    self.on_event(event[0], {"start": event[1],
                                             "end": event[2] if len(event) > 2 else None})
                except Exception:  # um aviso com defeito não pode matar o monitor
                    logger.exception("Falha no aviso do monitor de conexão")
        return event

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="conn-monitor")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # erro numa rodada não derruba o monitor
                logger.exception("Falha numa rodada do monitor de conexão")
            self._stop.wait(self.interval)
