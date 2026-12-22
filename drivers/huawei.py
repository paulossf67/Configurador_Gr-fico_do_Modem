"""Driver para ONTs Huawei EchoLife (HG8245/HG8245H, EG8145V5, HG8145V5
e similares, usados por Oi, Claro e Vivo fibra).

Driver fino: a interface web é HTML com login por formulário, então
herda tudo do Modem genérico (descoberta do formulário de login e das
páginas). Só ajusta o que é específico desta marca: as assinaturas
usadas na detecção automática.

Dados conhecidos (não inventados):
  IP: 192.168.100.1 (alguns modelos usam 192.168.1.1)
  Usuário: varia por modelo — root, telecomadmin ou Epuser
  Senha: na etiqueta do aparelho (não há senha padrão conhecida)

Experimental: nunca testado num aparelho real.
"""
from modem import Modem


class HuaweiModem(Modem):
    """ONT Huawei EchoLife, via interface HTML genérica."""

    SIGNATURES = ["Huawei", "EchoLife", "HG8245", "EG8145", "HG8145"]

    # False: usa a interface genérica de formulários HTML, não telas
    # próprias como o Intelbras.
    custom = False


try:
    from drivers.registry import register
    register("huawei", HuaweiModem)
except Exception:  # registry ainda não existe: o registro é opcional aqui
    pass
