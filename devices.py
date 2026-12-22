"""Lógica dos aparelhos da rede (sem Tkinter): histórico, tipo, portas, exportação."""
import csv
import html
import json
import logging
import re
import socket
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

COMMON_PORTS = {
    21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 139: "NetBIOS",
    443: "HTTPS", 445: "SMB (arquivos)", 515: "Impressão (LPD)", 554: "RTSP (câmera)",
    631: "Impressão (IPP)", 1883: "MQTT", 3389: "Área de trabalho remota",
    5000: "UPnP/NAS", 8000: "HTTP-alt", 8080: "HTTP-alt", 8554: "RTSP (câmera)",
    9100: "Impressora (RAW)", 62078: "iPhone/iPad",
}

_PHONE = re.compile(r"iphone|ipad|android|galaxy|redmi|xiaomi|poco|moto|pixel|oneplus", re.I)
_CAM = re.compile(r"hikvision|dahua|intelbras|reolink|tapo|ezviz|camera|cam-", re.I)
_TV = re.compile(r"\btv\b|roku|chromecast|bravia|webos|firetv|smarttv", re.I)
_PRINTER = re.compile(r"print|epson|canon|brother|hp ?(inc|laser)|lexmark|xerox", re.I)


# ---------- histórico ----------
def _store_path():
    from profiles import _fallback_data_dir  # noqa: PLC0415
    return _fallback_data_dir() / "devices.json"


def load_history(path=None):
    try:
        data = json.loads((path or _store_path()).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_history(data, path=None):
    p = path or _store_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        logger.warning("Não foi possível gravar o histórico de aparelhos: %s", e)


def set_nickname(history, mac, nickname):
    entry = history.setdefault(mac, {"first": time.strftime("%Y-%m-%d %H:%M"), "last": ""})
    entry["apelido"] = nickname.strip()


def set_trusted(history, mac, trusted=True):
    entry = history.setdefault(mac, {"first": time.strftime("%Y-%m-%d %H:%M"), "last": ""})
    entry["confiavel"] = bool(trusted)


def is_trusted(history, mac):
    return bool(history.get(mac, {}).get("confiavel"))


def situation(history, mac, is_new):
    """Texto da coluna Situação: 'Meu', 'NOVO' ou ''."""
    if is_trusted(history, mac):
        return "Meu ✔"
    return "NOVO" if is_new else ""


def update_history(history, rows):
    """Marca os MACs vistos agora. Devolve o conjunto dos que são novos."""
    now = time.strftime("%Y-%m-%d %H:%M")
    new = set()
    for r in rows:
        mac = r["mac"]
        if not re.match(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", mac):
            continue
        entry = history.get(mac)
        if entry is None:
            history[mac] = {"first": now, "last": now}
            new.add(mac)
        else:
            entry["last"] = now
    return new


# ---------- tipo do aparelho ----------
def classify(vendor, name, ports=(), is_gateway=False):
    if is_gateway:
        return "Roteador/modem"
    ports = set(ports)
    text = f"{vendor} {name}"
    if ports & {9100, 515, 631} or _PRINTER.search(text):
        return "Impressora"
    if ports & {554, 8554} or _CAM.search(text):
        return "Câmera"
    if 62078 in ports or _PHONE.search(text):
        return "Celular/tablet"
    if _TV.search(text):
        return "TV/streaming"
    if ports & {3389, 445, 139}:
        return "Computador"
    if "Raspberry" in vendor:
        return "Placa (Raspberry Pi)"
    if "Apple" in vendor:
        return "Apple"
    if vendor.startswith("MAC privado"):
        return "Celular/PC"
    return ""


# ---------- portas e nomes ----------
def _try_port(ip, port, timeout):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def scan_ports(ip, ports=None, timeout=0.6, stop=None):
    """Portas TCP abertas do aparelho (lista ordenada)."""
    ports = list(ports or COMMON_PORTS)

    def job(p):
        if stop is not None and stop.is_set():
            return None
        return p if _try_port(ip, p, timeout) else None

    with ThreadPoolExecutor(max(1, min(8, len(ports)))) as ex:
        return sorted(p for p in ex.map(job, ports) if p)


def http_title(ip, port=80, timeout=2):
    """Texto de <title> ou cabeçalho Server da página do aparelho ('' se não há)."""
    scheme = "https" if port in (443, 8443) else "http"
    try:
        import ssl  # noqa: PLC0415
        ctx = ssl._create_unverified_context() if scheme == "https" else None  # noqa: S323
        req = urllib.request.Request(f"{scheme}://{ip}:{port}/", headers={"User-Agent": "ConfiguradorModem"})
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:  # noqa: S310
            server = r.headers.get("Server", "")
            body = r.read(4096).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    return html.unescape((m.group(1) if m else server).strip())[:80]


def netbios_name(ip):
    """Nome NetBIOS (só Windows, via nbtstat). '' se não responder."""
    if sys.platform != "win32":
        return ""
    try:
        out = subprocess.run(["nbtstat", "-A", ip], capture_output=True, text=True,
                             errors="replace", timeout=4, creationflags=_NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"^\s*(\S+)\s+<00>\s+(?:UNIQUE|ÚNICO)", out, re.M | re.I)
    return m.group(1) if m else ""


# ---------- exportação ----------
COLUMNS = ("ip", "mac", "nome", "fabricante", "tipo", "apelido", "situacao", "primeira", "ultima")
HEADERS = ("IP", "MAC", "Nome", "Fabricante", "Tipo", "Apelido", "Situação", "Visto pela 1ª vez", "Visto por último")


def export_csv(rows, path):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:  # utf-8-sig: Excel abre acentos
        w = csv.writer(fh, delimiter=";")
        w.writerow(HEADERS)
        for r in rows:
            w.writerow([r.get(c, "") for c in COLUMNS])


def export_html(rows, path, title="Aparelhos na rede"):
    head = "".join(f"<th>{html.escape(h)}</th>" for h in HEADERS)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(r.get(c, '')))}</td>" for c in COLUMNS) + "</tr>"
        for r in rows)
    doc = (f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
           "<style>body{font-family:Segoe UI,sans-serif;margin:24px}table{border-collapse:collapse}"
           "th,td{border:1px solid #dbe2ea;padding:6px 10px;text-align:left}"
           "th{background:#2563eb;color:#fff}tr:nth-child(even){background:#f1f5f9}</style></head>"
           f"<body><h1>{html.escape(title)}</h1><p>Gerado em {time.strftime('%d/%m/%Y %H:%M')} — "
           f"{len(rows)} aparelho(s).</p><table><tr>{head}</tr>{body}</table></body></html>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(doc)
