# Como criar um driver novo

Um driver é o jeito de falar com uma marca de modem. Hoje há 8:
`generic` (HTML), `intelbras` (API), `tplink`, `dlink`, `technicolor`,
`huawei`, `zte` e `nokia`. Adicionar uma marca nova são 2 arquivos.

## 1. O driver (`drivers/minhamarca.py`)

```python
from drivers.base import RouterDriver
from drivers.registry import register

class MinhaMarcaModem(RouterDriver):
    # Textos que identificam o aparelho na página inicial ou no
    # cabeçalho Server. O fingerprint usa o primeiro que bater.
    SIGNATURES = ["MinhaMarca", "MODELO-123"]

    # custom = False: usa a interface genérica de formulários HTML.
    # custom = True: o driver tem telas próprias (como o Intelbras)
    # e precisa implementar wifi(), devices(), info() etc.
    custom = False

register("minhamarca", MinhaMarcaModem)
```

Se o modem usa a interface HTML comum (formulário de login e páginas
com `<form>`), não precisa escrever mais nada: o login genérico de
`RouterDriver` descobre o formulário e as páginas sozinho. Só escreva
código próprio quando o modem foge do comum — por exemplo, login por
API, senha embaralhada ou página em JavaScript. Nesse caso, sobrescreva
`login()`, `get()` e `submit()` no driver, como faz `intelbras.py`.

## 2. O perfil (`perfis/` ou embutido em `profiles.py`)

```json
{
  "id": "minhamarca-modelo",
  "name": "MinhaMarca Modelo 123",
  "host": "192.168.0.1",
  "user": "admin",
  "hint": "A senha está na etiqueta do aparelho.",
  "login_kind": "auto",
  "driver": "minhamarca",
  "scheme": "http",
  "signature": "MinhaMarca",
  "verified": false
}
```

- `driver`: o nome registrado no passo 1. Vazio usa o `login_kind`.
- `scheme`: `"http"`, `"https"` ou `"auto"` (tenta https, cai para http).
- `verified`: deixe `false` até testar num aparelho real. O programa
  mostra "(experimental)" e faz backup antes de salvar.

## 3. Como descobrir o protocolo de um modem novo

1. Abra a página do modem no navegador e aperte F12 > aba Rede.
2. Faça login e mude o nome do Wi-Fi, olhando o que o navegador enviou:
   endereço, método (GET/POST), campos e a resposta.
3. Repita os passos 1 e 2 no driver, rode `python exportar.py` e
   confira se as páginas salvas em `paginas/` batem com o que o
   navegador mostrou.
4. Teste num aparelho real: conectar, ler, trocar o Wi-Fi e voltar
   atrás com o backup. Só então marque `verified: true`.

## Regras

- Não invente endereço, campo ou senha: se não viu no navegador,
  não escreva no driver. Marque como experimental e diga o que falta.
- Se o modem novo usa login criptografado, captcha ou só aplicativo,
  o driver deve avisar isso com uma mensagem clara (veja o
  `TplinkModem.login()`), em vez de falhar sem explicar.
- Rode `python -m unittest discover -s tests -v` antes de entregar.
