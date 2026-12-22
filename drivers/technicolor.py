"""Driver para roteadores Technicolor / Sagemcom (Claro/NET: TC7210,
TG1692A, F@st 3890 e similares).

Interface HTML com login por formulário — o login genérico de Modem
já resolve: descobre o formulário da página inicial e monta o menu
pelos links. Este driver é fino: só ajusta as assinaturas para o
fingerprint/detecção.

Dados do aparelho (não inventados): IP 192.168.0.1, usuário admin,
senha de acesso na etiqueta do aparelho.
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

logger = logging.getLogger(__name__)


class TechnicolorModem(_Base):
    """Technicolor / Sagemcom (HTML). Interface genérica, não telas próprias."""

    SIGNATURES = ["Technicolor", "Sagemcom", "TC7210", "TG1692A"]
    custom = False


try:
    from drivers.registry import register
    register("technicolor", TechnicolorModem)
except Exception:  # noqa: BLE001
    pass
