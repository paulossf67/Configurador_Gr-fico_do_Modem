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
