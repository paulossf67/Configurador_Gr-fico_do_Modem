"""Lista os redirecionamentos de porta que o modem abriu por UPnP (sem Tkinter).

Aparelhos e programas (consoles, torrent, câmeras) pedem ao modem para abrir
portas para a internet. Aqui só LEMOS essa lista; para fechar uma porta,
use a página do modem. Tudo de rede é injetável para teste.
"""
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

SSDP_ADDR = ("239.255.255.250", 1900)
ST = "urn:schemas-upnp-org:device:InternetGatewayDevice:1"
SERVICES = ("urn:schemas-upnp-org:service:WANIPConnection:1",
            "urn:schemas-upnp-org:service:WANIPConnection:2",
            "urn:schemas-upnp-org:service:WANPPPConnection:1")
MAX_ENTRIES = 200


def discover(timeout=2.0):
    """URL de descrição do modem (LOCATION) ou '' se ninguém respondeu ao SSDP."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {ST}\r\n\r\n').encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(msg, SSDP_ADDR)
        data, _ = s.recvfrom(2048)
    except OSError:
        return ""
    finally:
        s.close()
    m = re.search(r"^location:\s*(\S+)", data.decode("utf-8", "replace"), re.I | re.M)
    return m.group(1) if m else ""


def http(url, data=None, headers=None, timeout=5):
    """(status, texto). Erro HTTP devolve o status (o UPnP responde 500 ao acabar a lista)."""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — URL vem da rede local
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def find_control(description_xml, location):
    """(URL de controle, tipo do serviço) do serviço WAN no XML do modem, ou ('', '')."""
    try:
        root = ET.fromstring(description_xml)
    except ET.ParseError:
        return "", ""
    for svc in root.iter():
        if not svc.tag.endswith("service"):
            continue
        fields = {c.tag.split("}")[-1]: (c.text or "").strip() for c in svc}
        if fields.get("serviceType") in SERVICES and fields.get("controlURL"):
            return urllib.parse.urljoin(location, fields["controlURL"]), fields["serviceType"]
    return "", ""


def _soap(service, index):
    return (f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            f's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:GetGenericPortMappingEntry xmlns:u="{service}">'
            f"<NewPortMappingIndex>{int(index)}</NewPortMappingIndex>"
            "</u:GetGenericPortMappingEntry></s:Body></s:Envelope>").encode()


def parse_entry(xml_text):
    """Um redirecionamento a partir da resposta SOAP, ou None."""
    def tag(name):
        m = re.search(rf"<{name}>([^<]*)</{name}>", xml_text)
        return m.group(1).strip() if m else ""
    if not tag("NewExternalPort"):
        return None
    return {"externa": tag("NewExternalPort"), "protocolo": tag("NewProtocol"),
            "ip": tag("NewInternalClient"), "interna": tag("NewInternalPort"),
            "descricao": tag("NewPortMappingDescription") or "(sem descrição)",
            "ativo": tag("NewEnabled") != "0"}


def list_mappings(location=None, http_fn=http, discover_fn=discover):
    """(lista de redirecionamentos, erro)."""
    location = location or discover_fn()
    if not location:
        return [], "Nenhum modem respondeu ao UPnP (ele pode estar desligado nessa função)."
    try:
        status, body = http_fn(location)
        control, service = find_control(body, location) if status == 200 else ("", "")
        if not control:
            return [], "O modem não oferece o serviço de redirecionamento por UPnP."
        out = []
        for i in range(MAX_ENTRIES):
            status, body = http_fn(control, _soap(service, i), {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": f'"{service}#GetGenericPortMappingEntry"'})
            if status != 200:
                break  # erro 713 (índice fora da lista) = acabou
            entry = parse_entry(body)
            if entry is None:
                break
            out.append(entry)
        return out, ""
    except (OSError, ValueError) as e:
        return [], f"Não foi possível ler o UPnP: {e}"
