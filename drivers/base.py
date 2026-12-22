"""Classe base de todos os drivers de modem do Configurador.

Um "driver" é a peça que sabe falar com um modem (ou família de modems):
como fazer login, como ler e gravar as configurações. O driver genérico
(`modem.Modem`, que lê formulários HTML) já é um driver válido — por isso
`RouterDriver` herda dele. Drivers de API (como o Intelbras) sobrescrevem
`login`/`get`/`submit` e põem `custom = True` quando têm telas próprias
no programa (em vez de formulários genéricos).

Interface que todo driver segue (herdada de `modem.Modem`, salvo quando
o driver sobrescreve):

    __init__(host, profile, timeout=10)
    login(user, password) -> True (levanta ModemError se falhar)
    logout()                 (não precisa fazer nada se não houver sessão)
    get(page) -> str         (conteúdo da página; para API, o driver pode
                              devolver outra coisa — veja custom=True)
    submit(page, form, values) -> str
    identify() -> str        (página inicial, usada na detecção automática)
    pages                    (dict {"Nome no menu": "página/recurso"})
    custom = False           (True só para drivers com telas próprias)
    SIGNATURES: list = []          (strings que identificam este modem no HTML
                              da página inicial ou nos cabeçalhos; usadas
                              pelo fingerprint do registry)

Como criar um driver novo (exemplo mínimo, arquivo drivers/tplink.py):

    from drivers.base import RouterDriver
    from drivers.registry import register

    class TPLinkModem(RouterDriver):
        SIGNATURES = ["tplink", "archer"]

        def login(self, user, password):
            ...  # usa self._open() / self.base, como modem.Modem faz

    register("tplink", TPLinkModem)

Depois disso, um perfil JSON com `"driver": "tplink"` usa esse driver, e
`fingerprint()` o encontra sozinho na detecção automática. O registro no
fim do módulo é o que vale: `drivers/__init__.py` também tenta descobrir
drivers novos sozinho, mas o `register()` explícito não depende disso.
"""
from modem import Modem


class RouterDriver(Modem):
    """Base de todo driver. Herda o driver genérico (HTML) de modem.Modem.

    Drivers de API sobrescrevem login/get/submit e, quando tiverem telas
    próprias no programa, definem custom = True (como IntelbrasModem).
    """

    custom = False
    SIGNATURES: list = []
