"""Teste de velocidade simples (servidores públicos da Cloudflare).

Baixa e envia dados aleatórios por alguns segundos e calcula Mbps.
Só trafega dados de teste: nada do modem nem do usuário é enviado.
"""
import os
import time
import urllib.request

DOWN_URL = "https://speed.cloudflare.com/__down?bytes={n}"
UP_URL = "https://speed.cloudflare.com/__up"
UA = {"User-Agent": "ConfiguradorModem"}


def _mbps(nbytes, seconds):
    return round(nbytes * 8 / 1_000_000 / seconds, 1) if seconds > 0 else 0.0


def download(seconds=6, chunk=10_000_000, stop=None, progress=None):
    """Mbps de download, baixando blocos até esgotar o tempo."""
    total, t0 = 0, time.perf_counter()
    while time.perf_counter() - t0 < seconds and not (stop and stop.is_set()):
        req = urllib.request.Request(DOWN_URL.format(n=chunk), headers=UA)
        with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310
            while True:
                part = r.read(65536)
                if not part:
                    break
                total += len(part)
                if progress:
                    progress(_mbps(total, time.perf_counter() - t0))
                if time.perf_counter() - t0 >= seconds:
                    break
    return _mbps(total, time.perf_counter() - t0)


def upload(seconds=5, chunk=2_000_000, stop=None, progress=None):
    """Mbps de upload, enviando blocos aleatórios até esgotar o tempo."""
    total, t0 = 0, time.perf_counter()
    payload = os.urandom(chunk)
    while time.perf_counter() - t0 < seconds and not (stop and stop.is_set()):
        req = urllib.request.Request(UP_URL, data=payload, headers={**UA, "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
            r.read()
        total += chunk
        if progress:
            progress(_mbps(total, time.perf_counter() - t0))
    return _mbps(total, time.perf_counter() - t0)


def run(progress=None, stop=None):
    """(download_mbps, upload_mbps, latencia_ms)."""
    t0 = time.perf_counter()
    urllib.request.urlopen(urllib.request.Request(DOWN_URL.format(n=0), headers=UA), timeout=10).read()  # noqa: S310
    lat = round((time.perf_counter() - t0) * 1000)
    if progress:
        progress("Baixando...", None)
    d = download(stop=stop, progress=(lambda v: progress("Baixando...", v)) if progress else None)
    if progress:
        progress("Enviando...", None)
    u = upload(stop=stop, progress=(lambda v: progress("Enviando...", v)) if progress else None)
    return d, u, lat
