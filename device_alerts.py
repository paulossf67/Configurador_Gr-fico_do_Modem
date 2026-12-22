"""Alerta de aparelho novo na rede (sem Tkinter): lógica e vigia em segundo plano.

O vigia roda numa daemon thread, varre a rede de tempos em tempos e avisa
quando aparece um MAC que ainda não é conhecido. Ele NÃO toca em Tkinter:
o callback ``on_new`` é chamado na thread do vigia, e quem chama (o app.py)
é responsável por mostrar o aviso na thread da interface (fila + ``after()``).
"""

import logging
import re
import threading

logger = logging.getLogger(__name__)

_MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")

#: Chave usada no dicionário de settings (config.json) para esta função.
SETTINGS_KEY = "alertas_novo_aparelho"

#: Intervalo padrão entre varreduras, em minutos.
DEFAULT_INTERVAL_MINUTES = 10

#: Intervalo mínimo aceito, em minutos.
MIN_INTERVAL_MINUTES = 1


def normalize_mac(mac):
    """Normaliza um MAC para maiúsculas com ":". Devolve "" se inválido."""
    if not mac:
        return ""
    mac = str(mac).strip().upper().replace("-", ":")
    return mac if _MAC_RE.match(mac) else ""


def _row_fields(row):
    """Extrai (mac, ip, nome) de um aparelho escaneado.

    Aceita dict (como o ``enrich()`` de netscan.py devolve, com chaves
    ``mac``/``ip``/``nome`` ou ``hostname``) ou tupla ``(ip, mac, nome)``
    (como o ``scan()`` de netscan.py devolve).
    """
    if isinstance(row, dict):
        nome = row.get("nome") or row.get("hostname") or row.get("name") or ""
        return row.get("mac", ""), row.get("ip", ""), nome
    try:
        ip, mac, nome = row
    except (TypeError, ValueError):
        return "", "", ""
    return mac, ip, nome


def find_new_devices(known_macs, scanned, gateway_mac=None):
    """Devolve os aparelhos escaneados cujo MAC ainda não é conhecido.

    ``known_macs`` é o conjunto de MACs já conhecidos (as chaves do
    histórico de aparelhos, em maiúsculas com ":"). ``scanned`` é a lista
    escaneada. MAC vazio ou inválido é ignorado, assim como o MAC do
    próprio modem/gateway (``gateway_mac``). Cada aparelho novo aparece
    uma só vez, mesmo que o scan o traga duplicado. O resultado é uma
    lista de dicts ``{"mac": ..., "ip": ..., "nome": ...}`` com o MAC
    normalizado.
    """
    known = {normalize_mac(m) for m in (known_macs or ())} - {""}
    gateway = normalize_mac(gateway_mac)
    new = []
    seen = set()
    for row in scanned or ():
        mac, ip, nome = _row_fields(row)
        mac = normalize_mac(mac)
        if not mac or mac in known or mac == gateway or mac in seen:
            continue
        seen.add(mac)
        new.append({"mac": mac, "ip": ip or "", "nome": (nome or "").strip()})
    return new


def beep():
    """Toca um aviso sonoro no Windows. Sem winsound, não faz nada."""
    try:
        import winsound  # noqa: PLC0415  (só existe no Windows)
        winsound.Beep(880, 300)
    except Exception:  # noqa: BLE001  (sem som, o alerta continua visual)
        pass


ALARM_TONES = ((1000, 180), (1400, 180), (1000, 180), (1400, 280))  # (Hz, ms)


def alarm(tones=ALARM_TONES):
    """Toca um alarme de 4 tons (mais forte que um beep só) sem travar a interface.

    Roda numa daemon thread porque winsound.Beep bloqueia até o tom acabar.
    Sem winsound (Linux/macOS) não faz nada: o aviso continua visual.
    """
    def play():
        try:
            import winsound  # noqa: PLC0415
            for freq, ms in tones:
                winsound.Beep(freq, ms)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=play, name="device-alarm", daemon=True).start()


#: Repetições do alarme enquanto o aviso estiver aberto, e intervalo entre elas (s).
ALARM_REPEATS = 5
ALARM_EVERY_SECONDS = 10

SOUNDS = {"alarme": ALARM_TONES, "simples": ((880, 300),), "nenhum": ()}
SOUND_NAMES = {"alarme": "Alarme (4 tons)", "simples": "Beep simples", "nenhum": "Sem som"}


def normalize_cfg(cfg):
    """Configuração do alerta com valores válidos (usada pelo app e pelos testes)."""
    cfg = cfg if isinstance(cfg, dict) else {}

    def num(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    sound = cfg.get("som", "alarme")
    return {"enabled": bool(cfg.get("enabled", True)),
            "interval_minutes": num("interval_minutes", DEFAULT_INTERVAL_MINUTES, 1, 1440),
            "repetir": num("repetir", ALARM_REPEATS - 1, 0, 10),   # repetições além da primeira
            "som": sound if sound in SOUNDS else "alarme",
            "notificacao": bool(cfg.get("notificacao", True))}


_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$t = [System.Security.SecurityElement]::Escape($env:CM_TITLE)
$m = [System.Security.SecurityElement]::Escape($env:CM_MSG)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$m</text></binding></visual></toast>")
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notify(title, message):
    """Notificação do Windows (central de notificações), sem programas extras.

    Título e texto vão por variáveis de ambiente e são escapados em XML no
    PowerShell: nome de aparelho (vem da rede) nunca vira código nem marcação.
    Sem Windows ou se falhar, não faz nada: o aviso na tela continua.
    """
    import os
    import subprocess
    import sys
    if sys.platform != "win32":
        return False

    def run():
        env = dict(os.environ, CM_TITLE=str(title)[:120], CM_MSG=str(message)[:400])
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _TOAST_PS],
                           env=env, capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:  # noqa: BLE001
            logger.debug("Notificação do Windows falhou", exc_info=True)
    threading.Thread(target=run, name="device-toast", daemon=True).start()
    return True


class DeviceWatcher:
    """Vigia aparelhos novos em segundo plano (daemon thread).

    ``scan_fn`` é a função que devolve a lista escaneada (sem argumentos).
    ``known_macs_fn`` devolve o conjunto de MACs conhecidos (sem
    argumentos). ``on_new`` é chamado com a lista de aparelhos novos
    (dicts ``{"mac", "ip", "nome"}``) — na thread do vigia; quem chama
    deve mostrar o aviso na thread da interface.

    ``settings`` é o dicionário de configurações (ex.: o ``config.json``
    carregado); lê ``settings["alertas_novo_aparelho"]`` com as chaves
    ``enabled`` e ``interval_minutes``. ``interval_minutes`` (padrão 10,
    mínimo 1) pode ser sobrescrito por ``interval_seconds`` (gancho para
    testes). ``stop`` pode ser um ``threading.Event`` ou um callable que
    devolve True quando é para parar; se não for passado, o vigia cria
    o seu próprio evento (use ``stop()`` para pará-lo).
    """

    def __init__(self, scan_fn, known_macs_fn, on_new, interval_minutes=None,
                 settings=None, gateway_mac=None, interval_seconds=None,
                 stop=None):
        self.scan_fn = scan_fn
        self.known_macs_fn = known_macs_fn
        self.on_new = on_new
        self.gateway_mac = normalize_mac(gateway_mac)
        self._thread = None
        self._external_stop = None
        if isinstance(stop, threading.Event):
            self._stop_event = stop
        elif callable(stop):
            self._stop_event = threading.Event()
            self._external_stop = stop
        else:
            self._stop_event = threading.Event()

        alert_settings = {}
        if isinstance(settings, dict):
            alert_settings = settings.get(SETTINGS_KEY) or {}
        if interval_minutes is None:
            interval_minutes = alert_settings.get(
                "interval_minutes", DEFAULT_INTERVAL_MINUTES)
        try:
            interval_minutes = float(interval_minutes)
        except (TypeError, ValueError):
            interval_minutes = DEFAULT_INTERVAL_MINUTES
        if interval_seconds is not None:
            self._interval_seconds = max(float(interval_seconds), 0.01)
        else:
            self._interval_seconds = max(
                interval_minutes, MIN_INTERVAL_MINUTES) * 60.0
        self.enabled = bool(alert_settings.get("enabled", True))

    def is_enabled(self):
        """True se o alerta está ligado nas configurações."""
        return self.enabled

    def start(self):
        """Inicia o vigia. Devolve False e não inicia se estiver desligado
        nas configurações ou se já estiver rodando."""
        if not self.enabled:
            logger.info("Alerta de aparelho novo desligado nas configurações.")
            return False
        if self._thread is not None and self._thread.is_alive():
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="device-watcher", daemon=True)
        self._thread.start()
        return True

    def stop(self):
        """Para o vigia (se ele estiver rodando)."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)
        self._thread = None

    def _stopped(self):
        if self._stop_event.is_set():
            return True
        return bool(self._external_stop and self._external_stop())

    def _run(self):
        while not self._stopped():
            try:
                scanned = self.scan_fn()
                known = self.known_macs_fn()
                new = find_new_devices(known, scanned, self.gateway_mac)
                if new:
                    try:
                        self.on_new(new)
                    except Exception:  # noqa: BLE001
                        logger.exception("Erro no aviso de aparelho novo")
            except Exception:  # noqa: BLE001
                # Erro de scan não mata o vigia: tenta de novo no próximo
                # intervalo.
                logger.exception("Falha na varredura do vigia de aparelhos")
            # Espera o intervalo (acorda antes se o vigia for parado).
            self._stop_event.wait(self._interval_seconds)
            if self._external_stop and self._external_stop():
                break
