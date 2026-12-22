"""Driver para roteadores Multilaser RE163 (RE160 e similares).

Interface HTML com login por formulário — o login genérico de Modem
já resolve: descobre o formulário da página inicial e monta o menu
pelos links. Este driver é fino: só ajusta as assinaturas para o
fingerprint/detecção.

Dados do aparelho (pesquisados, não inventados): IP 192.168.0.1,
usuário admin, senha admin. Em alguns modelos/firmwares a senha vem
em branco em vez de "admin" — a etiqueta vence qualquer lista.

Dúvidas que ficaram: o RE160 não foi confirmado modelo a modelo
(fontes falam do RE163 e da linha RE em geral); alguns relatos citam
192.168.1.1 para outros modelos Multilaser, mas o RE163 é
192.168.0.1 em todas as fontes encontradas.
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

logger = logging.getLogger(__name__)


class MultilaserModem(_Base):
    """Multilaser RE163 (HTML). Interface genérica, não telas próprias."""

    SIGNATURES = ["Multilaser", "RE163", "RE160"]
    custom = False


try:
    from drivers.registry import register
    register("multilaser", MultilaserModem)
except Exception:  # noqa: BLE001
    pass
