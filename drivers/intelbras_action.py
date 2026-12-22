"""Driver para roteadores Intelbras ACtion RG 1200 / RF 1200 / R1200.

É a mesma linha ACtion e a mesma interface nas fontes pesquisadas
(o RG 1200 e o RF 1200 aparecem sempre juntos), então um driver só
cobre os três. Painel HTML no navegador ("Configurações da rede
Wi-Fi" etc.) — o login genérico de Modem já resolve. Este driver é
fino: só ajusta as assinaturas para o fingerprint/detecção.

Dados do aparelho (pesquisados, não inventados): IP 10.0.0.1
(também abre em meuintelbras.local), usuário admin, senha admin nos
modelos antigos; nos firmwares novos a senha é criada no primeiro
acesso. A etiqueta vence qualquer lista.

ATENÇÃO: este NÃO é o GF1200. O GF1200 usa a API /api/v1 (driver
"intelbras"); o ACtion usa painel HTML (driver "intelbras-action").
Por isso as assinaturas aqui são só de modelo ("RG 1200",
"RF 1200"...) e nunca a palavra "Intelbras" sozinha: ela aparece
na página dos dois aparelhos e faria o fingerprint confundir um
com o outro. Pelo mesmo motivo, nunca use "Action" sozinho como
assinatura — toda página com formulário tem `action=` no HTML e
bateria em qualquer modem.
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

logger = logging.getLogger(__name__)


class IntelbrasActionModem(_Base):
    """Intelbras ACtion RG/RF 1200 (HTML). Interface genérica."""

    # Nome no registry (a descoberta em drivers/__init__.py derivaria
    # "intelbrasaction" do nome da classe; o certo é "intelbras-action").
    DRIVER_NAME = "intelbras-action"
    SIGNATURES = ["RG 1200", "RF 1200", "R1200", "meuintelbras",
                  "ACtion RG", "ACtion RF"]
    custom = False


try:
    from drivers.registry import register
    register("intelbras-action", IntelbrasActionModem)
except Exception:  # noqa: BLE001
    pass
