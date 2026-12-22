"""Registro de drivers de modem.

`DRIVERS` é um dicionário nome -> classe de driver. Cada driver de marca
se registra ao ser importado (chamada `register()` no fim do módulo dele,
veja `drivers/base.py`). A base só garante "generic" e "intelbras";
os demais são opcionais e registrados quando os módulos existem.

Não importa nada de modem/intelbras aqui de propósito: este módulo é
puro e pode ser importado por qualquer driver sem risco de ciclo.
"""
import importlib

DRIVERS: dict = {}


def register(name, cls):
    """Registra um driver com um nome (ex.: register("tplink", TPLinkModem))."""
    DRIVERS[name] = cls


def get_driver(name):
    """Devolve a classe do driver `name`, ou None se não existir.

    Se o nome ainda não estiver registrado, tenta importar o módulo do
    driver (top-level, ex.: "intelbras", ou "drivers.<nome>"); o módulo
    se registra ao ser importado. Assim a base funciona mesmo quando o
    pacote `drivers` foi carregado antes de o driver existir.
    """
    cls = DRIVERS.get(name)
    if cls is not None:
        return cls
    for module_name in (name, f"drivers.{name}"):
        try:
            importlib.import_module(module_name)
        except ImportError:
            continue
        cls = DRIVERS.get(name)
        if cls is not None:
            return cls
    return None


def fingerprint(html, headers=None):
    """Identifica o driver pela página inicial e/ou cabeçalhos.

    Percorre TODOS os drivers registrados e devolve o nome do driver
    cuja assinatura aparecer no html (sem diferenciar maiúsculas e
    minúsculas) ou nos cabeçalhos. Se nenhum bater, devolve None.
    O genérico tem SIGNATURES = [] e nunca bate: ele é o fallback,
    nunca um palpite.

    Desempate entre drivers da mesma marca (ex.: Intelbras GF1200 x
    ACtion, que têm "Intelbras" na página): prefere a assinatura com
    número de modelo (ex.: "RG 1200" ganha de "intelbras"), porque o
    modelo distingue e a marca não; entre as com número, ganha a mais
    longa; empatando tudo, vale a ordem de registro. Sem isso, um
    ACtion RG 1200 seria identificado como GF1200 (API) e o login
    falharia, pois o ACtion usa painel HTML.
    """
    text = (html or "").lower()
    header_text = ""
    if headers:
        if isinstance(headers, dict):
            header_text = " ".join(f"{k}: {v}" for k, v in headers.items()).lower()
        else:
            header_text = str(headers).lower()
    matches = []  # (tem_número, tamanho, ordem, nome)
    for order, (name, cls) in enumerate(DRIVERS.items()):
        for sig in getattr(cls, "SIGNATURES", []) or []:
            sig = str(sig).lower()
            if sig and (sig in text or sig in header_text):
                matches.append((any(c.isdigit() for c in sig),
                                len(sig), -order, name))
                break  # uma assinatura por driver basta
    if not matches:
        return None
    # Tem número primeiro, depois a mais longa, depois a ordem de registro.
    matches.sort(key=lambda m: (m[0], m[1], m[2]), reverse=True)
    return matches[0][3]
