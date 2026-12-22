"""Ferramentas de rede (sem Tkinter): latência, portas perigosas, canais Wi-Fi, DNS e Wake-on-LAN.

Tudo recebe as funções de rede por parâmetro (ping, consulta, etc.) para
poder ser testado sem rede. Nada aqui usa senha.
"""
import ipaddress
import logging
import random
import re
import socket
import statistics
import struct
import subprocess
import sys
import time

import devices

logger = logging.getLogger(__name__)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------- 1. latência e perda ----------
def ping_ms(host, timeout_ms=1000, run=subprocess.run):
    """Tempo de resposta em ms (float) ou None se não respondeu."""
    if sys.platform == "win32":
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), host]
    try:
        p = run(cmd, capture_output=True, text=True, errors="replace",
                timeout=timeout_ms / 1000 + 3, creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    m = re.search(r"(?:tempo|time)\s*([<=])\s*([\d.,]+)\s*ms", p.stdout or "", re.I)
    if not m:
        return None
    return 0.5 if m.group(1) == "<" else float(m.group(2).replace(",", "."))


def latency_stats(samples):
    """samples: lista de ms ou None (perda). -> dict com enviados, perda %, média, máx e jitter."""
    ok = [s for s in samples if s is not None]
    n = len(samples)
    return {
        "sent": n,
        "loss": round(100 * (n - len(ok)) / n, 1) if n else 0.0,
        "avg": round(statistics.fmean(ok), 1) if ok else None,
        "max": round(max(ok), 1) if ok else None,
        "jitter": round(statistics.pstdev(ok), 1) if len(ok) > 1 else 0.0,
    }


def latency_verdict(stats_by_target, gateway="gateway"):
    """Diz onde está o problema comparando o modem (gateway) com a internet."""
    gw = stats_by_target.get(gateway)
    net = [s for k, s in stats_by_target.items() if k != gateway]
    if gw is None or gw["sent"] == 0:
        return "Sem dados do modem para comparar."

    def bad(s):
        return s["loss"] >= 5 or (s["avg"] or 0) > 150 or s["jitter"] > 50
    if gw["loss"] >= 100:
        return "O modem não responde: confira o cabo/Wi-Fi do seu PC até ele."
    if bad(gw):
        return ("Há perda ou atraso já até o modem: o problema é no Wi-Fi/cabo local "
                "(sinal fraco, interferência ou rede congestionada).")
    if net and all(s["loss"] >= 100 for s in net):
        return "O modem responde, mas a internet não: problema na operadora ou no cabo/fibra do modem."
    # Um destino que nunca responde ao ping enquanto os outros respondem só bloqueia ICMP
    # (o 1.1.1.1 faz isso em algumas redes): não conta como problema.
    alive = [s for s in net if s["loss"] < 100]
    if any(bad(s) for s in alive):
        return "Rede local boa, mas a internet oscila ou está lenta: o problema tende a ser da operadora."
    return "Conexão estável: sem perda relevante e com atraso baixo."


# ---------- 2. portas perigosas ----------
# porta -> (gravidade, explicação)
RISKY_PORTS = {
    23: ("alto", "Telnet aberto: acesso remoto sem criptografia, muito atacado."),
    21: ("medio", "FTP aberto: senha trafega sem criptografia."),
    3389: ("alto", "Área de trabalho remota (RDP) aberta: alvo comum de ataque."),
    5900: ("alto", "VNC aberto: controle remoto da tela, quase sempre sem proteção forte."),
    7547: ("alto", "TR-069 aberto: gerenciamento remoto da operadora, já explorado em ataques."),
    554: ("medio", "Câmera com vídeo (RTSP) acessível na rede: confira se a senha não é a de fábrica."),
    8554: ("medio", "Câmera com vídeo (RTSP) acessível na rede: confira se a senha não é a de fábrica."),
    1883: ("medio", "MQTT aberto: aparelhos IoT costumam não exigir senha."),
}
AUDIT_PORTS = tuple(RISKY_PORTS)


def audit_ports(rows, scan_fn=None, stop=None, gateway=""):
    """Procura portas perigosas. rows: dicts com ip/nome/apelido. -> [(nivel, mensagem)]."""
    scan_fn = scan_fn or (lambda ip: devices.scan_ports(ip, ports=AUDIT_PORTS, stop=stop))
    findings = []
    for r in rows:
        if stop is not None and stop.is_set():
            break
        ip = r["ip"]
        who = r.get("apelido") or r.get("nome") or r.get("fabricante") or ""
        label = f"{ip} ({who})" if who else ip
        if ip == gateway:
            label += " [modem]"
        for port in scan_fn(ip):
            level, text = RISKY_PORTS.get(port, ("info", f"Porta {port} aberta."))
            if ip == gateway and port == 23:
                level = "alto"
            findings.append((level, f"{label} — porta {port}: {text}"))
    order = {"alto": 0, "medio": 1, "info": 2}
    return sorted(findings, key=lambda f: order.get(f[0], 3))


# ---------- 4. canais Wi-Fi ----------
def parse_wlan_networks(text):
    """Lê `netsh wlan show networks mode=bssid` -> [{ssid, signal, channel}]."""
    nets, ssid = [], ""
    cur = None
    for line in text.splitlines():
        m = re.match(r"\s*SSID\s+\d+\s*:\s*(.*)$", line)
        if m:
            ssid = m.group(1).strip()
            continue
        m = re.match(r"\s*(?:Signal|Sinal)\s*:\s*(\d+)\s*%", line, re.I)
        if m:
            cur = {"ssid": ssid or "(oculta)", "signal": int(m.group(1)), "channel": None}
            nets.append(cur)
            continue
        m = re.match(r"\s*(?:Channel|Canal)\s*:\s*(\d+)", line, re.I)
        if m and cur is not None and cur["channel"] is None:
            cur["channel"] = int(m.group(1))
    return [n for n in nets if n["channel"] is not None]


def scan_wifi(run=subprocess.run):
    """(redes, erro). Só Windows."""
    if sys.platform != "win32":
        return [], "A leitura das redes Wi-Fi só funciona no Windows."
    try:
        p = run(["netsh", "wlan", "show", "networks", "mode=bssid"], capture_output=True,
                timeout=15, creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError) as e:
        return [], f"Não foi possível ler as redes: {e}"
    raw = p.stdout or b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp850", errors="replace")
    nets = parse_wlan_networks(text)
    if not nets:
        return [], "Nenhuma rede encontrada (o Wi-Fi do PC está ligado?)."
    return nets, ""


def channel_congestion(nets):
    """Carga de cada canal 2,4 GHz (1-13): soma dos sinais dos canais que se sobrepõem (±4)."""
    two = [n for n in nets if 1 <= n["channel"] <= 13]
    load = {}
    for ch in range(1, 14):
        load[ch] = sum(n["signal"] for n in two if abs(n["channel"] - ch) <= 4)
    return load


def best_channel(nets):
    """Entre 1, 6 e 11 (os que não se sobrepõem), o menos congestionado."""
    load = channel_congestion(nets)
    return min((1, 6, 11), key=lambda c: (load[c], c)), load


# ---------- 5. DNS ----------
def _dns_query(name, qtype=1):
    tid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    return tid, header + q + struct.pack(">HH", qtype, 1)


def dns_ask(server, name, timeout=2.0):
    """Pergunta `name` ao DNS `server`. -> (ms, rcode, nº de respostas) ou None se não respondeu."""
    tid, pkt = _dns_query(name)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.sendto(pkt, (server, 53))
        data, _ = s.recvfrom(1024)
        ms = (time.perf_counter() - t0) * 1000
    except OSError:
        return None
    finally:
        s.close()
    if len(data) < 12 or struct.unpack(">H", data[:2])[0] != tid:
        return None
    flags, _qd, an = struct.unpack(">HHH", data[2:8])
    return round(ms, 1), flags & 0xF, an


DNS_SERVERS = {"Cloudflare": "1.1.1.1", "Google": "8.8.8.8", "Quad9": "9.9.9.9"}
TEST_NAMES = ("google.com", "wikipedia.org", "microsoft.com")


def dns_benchmark(servers, ask=dns_ask, names=TEST_NAMES):
    """servers: {nome: ip}. -> [{name, ip, ms, hijack}] ordenado do mais rápido ao mais lento.

    `hijack` = o servidor devolveu resposta para um domínio que não existe
    (sinal de DNS que redireciona para páginas de anúncio ou pior).
    """
    fake = f"naoexiste-{random.randint(10**8, 10**9)}.com"
    out = []
    for name, ip in servers.items():
        times = []
        for n in names:
            r = ask(ip, n)
            if r is not None and r[1] == 0 and r[2] > 0:
                times.append(r[0])
        fk = ask(ip, fake)
        hijack = bool(fk and fk[1] == 0 and fk[2] > 0)
        out.append({"name": name, "ip": ip,
                    "ms": round(statistics.median(times), 1) if times else None,
                    "hijack": hijack})
    return sorted(out, key=lambda r: (r["ms"] is None, r["ms"] or 0))


# ---------- 6. Wake-on-LAN ----------
_MAC = re.compile(r"^([0-9A-F]{2}[:-]){5}[0-9A-F]{2}$", re.I)


def magic_packet(mac):
    if not _MAC.match(mac or ""):
        raise ValueError(f"MAC inválido: {mac!r}")
    raw = bytes.fromhex(re.sub(r"[:-]", "", mac))
    return b"\xff" * 6 + raw * 16


def send_wol(mac, broadcast="255.255.255.255", port=9):
    pkt = magic_packet(mac)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(pkt, (broadcast, port))
    finally:
        s.close()


# ---------- modem fora da rede do PC ----------
def reach_hint(host, local_net, my_ip=""):
    """Dica quando o modem está fora da rede do PC; '' se está na mesma rede (ou não dá para saber).

    O erro de conexão por timeout é igual para "modem desligado" e "PC no Wi-Fi errado";
    comparar o IP do modem com a rede do PC separa os dois casos.
    """
    try:
        if local_net is None or ipaddress.ip_address(host) in local_net:
            return ""
    except ValueError:
        return ""
    guess = next(local_net.hosts(), None)
    who = f" (IP {my_ip})" if my_ip else ""
    tip = f" O roteador desta rede costuma ser {guess}; use 'Procurar modem'." if guess else ""
    return (f"Seu PC está na rede {local_net}{who}, mas o modem {host} está fora dela: "
            f"você deve estar no Wi-Fi ou cabo errado.{tip}")


# ---------- 9. conflito e troca de IP ----------
def own_duplicate_ips(run=subprocess.run):
    """IPs do próprio PC que o Windows marcou como duplicados (conflito confirmado)."""
    if sys.platform != "win32":
        return []
    cmd = ("Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -match 'Dup' } "
           "| ForEach-Object { $_.IPAddress }")
    try:
        p = run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                errors="replace", timeout=10, creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError):
        return []
    return [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]


def ip_owner_changes(previous, rows):
    """Compara com a última verificação. previous: {ip: mac}; rows: [(ip, mac, ...)].

    Devolve ([(ip, mac_antigo, mac_novo)], mapa_atual). Um IP que passou para outro
    aparelho pode ser troca normal do DHCP ou conflito de IP: o ARP só guarda um
    dono por IP, então não dá para separar os dois casos só olhando a rede.
    """
    current = {ip: mac.upper() for ip, mac, *_ in rows if mac}
    changes = [(ip, previous[ip], mac) for ip, mac in sorted(current.items())
               if ip in previous and previous[ip] != mac]
    return changes, current


# ---------- 3. uso de banda por aparelho (se o modem expuser contadores) ----------
_COUNTER_KEY = re.compile(r"rx|tx|recv|receiv|sent|byte|traffic|upload|download|flow", re.I)
_MAC_ANY = re.compile(r"([0-9A-F]{2}[:-]){5}[0-9A-F]{2}", re.I)
_NAME_KEYS = ("alias", "hostname", "host_name", "name", "device_name", "devicename", "ip", "ipaddr")


def device_mac(dev):
    """MAC (maiúsculo, com ':') de um dict de aparelho do modem, ou ''."""
    for v in dev.values():
        if isinstance(v, str) and _MAC_ANY.fullmatch(v.strip()):
            return v.strip().upper().replace("-", ":")
    return ""


def device_label(dev):
    low = {str(k).lower(): v for k, v in dev.items()}
    for k in _NAME_KEYS:
        if low.get(k):
            return str(low[k])
    return device_mac(dev)


def find_counters(dev):
    """Campos numéricos do aparelho que parecem contadores de tráfego. {campo: valor}."""
    out = {}
    for k, v in dev.items():
        if isinstance(v, bool) or not _COUNTER_KEY.search(str(k)):
            continue
        try:
            out[str(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out


def snapshot_counters(devs):
    """{mac: {'label': ..., 'counters': {...}}} só dos aparelhos que têm contador."""
    snap = {}
    for d in devs:
        if not isinstance(d, dict):
            continue
        mac, counters = device_mac(d), find_counters(d)
        if mac and counters:
            snap[mac] = {"label": device_label(d), "counters": counters}
    return snap


def traffic_rates(prev, cur, seconds):
    """Taxa em bytes/s por aparelho e contador entre duas fotos.

    Contador que diminuiu (modem reiniciou ou zerou) é ignorado naquela rodada.
    Devolve [(rótulo, mac, campo, bytes_por_s)] do maior para o menor.
    """
    if seconds <= 0:
        return []
    rows = []
    for mac, now in cur.items():
        before = prev.get(mac)
        if not before:
            continue
        for key, val in now["counters"].items():
            old = before["counters"].get(key)
            if old is None or val < old:
                continue
            rows.append((now["label"], mac, key, (val - old) / seconds))
    return sorted(rows, key=lambda r: -r[3])


def human_rate(bps):
    for unit, div in (("MB/s", 1_000_000), ("KB/s", 1_000)):
        if bps >= div:
            return f"{bps / div:.1f} {unit}"
    return f"{bps:.0f} B/s"
