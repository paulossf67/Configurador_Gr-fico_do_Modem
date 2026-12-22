"""Driver para roteadores D-Link DIR (615, 841, 842 e similares).

Interface HTML com login por formulário (POST /login.cgi) e páginas
.asp — o login genérico de Modem já resolve: descobre o formulário
da página inicial e monta o menu pelos links. Este driver é fino:
só ajusta as assinaturas para o fingerprint/detecção.

Dados do aparelho (não inventados): IP 192.168.0.1, usuário admin,
senha em branco ou "admin" (varia por modelo; está na etiqueta).
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

logger = logging.getLogger(__name__)


class DlinkModem(_Base):
    """D-Link DIR (HTML). Interface genérica, não telas próprias."""

    SIGNATURES = ["D-Link", "DLink", "DIR-"]
    custom = False


try:
    from drivers.registry import register
    register("dlink", DlinkModem)
except Exception:  # noqa: BLE001
    pass
