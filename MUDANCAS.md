## Versão 1.11.0 — ferramentas de rede e compartilhamentos

- **Compartilhamento** (`share_helper.py`): na janela de aparelhos, o botão
  "Compartilhamento" abre uma janela com 4 abas: *Pastas e impressoras*
  (testa as portas 445/139/631/9100/515 e lista os compartilhamentos com
  `net view`, abrindo `\\IP\pasta` no Explorer), *Diagnóstico* (ping, mesma
  sub-rede, porta 445, perfil de rede Público/Particular, nome e listagem,
  com a provável causa), *IP fixo* (passo a passo da reserva de DHCP no
  modem; não configura o modem sozinho) e *Guia*. Nenhuma senha é pedida
  nem guardada.
- **Ferramentas** (`net_tools.py`, `net_tools_ui.py`; botão "Ferramentas"):
  *Latência* (20 pings no modem e na internet, com perda, média, variação
  e onde está o problema; um destino que só bloqueia ping não conta como
  queda), *Segurança* (Telnet, FTP, RDP, VNC, TR-069, câmeras e MQTT
  abertos), *Canais Wi-Fi* (lê as redes vizinhas e sugere 1, 6 ou 11),
  *DNS* (compara tempos e detecta DNS que redireciona domínios que não
  existem), *Conflito de IP* (duplicado no PC e IP que mudou de aparelho),
  *Uso por aparelho* (lê os contadores de tráfego do modem; se o modelo não
  informar, mostra os campos que ele devolve), *Quedas*, *Portas (UPnP)*,
  *Ligar PC (WoL)* e *Relatório* (HTML).
- **Monitor de conexão** (`conn_monitor.py`): testa a internet em segundo
  plano (8.8.8.8, 1.1.1.1, 9.9.9.9; só é queda quando todos falham por
  3 rodadas), registra cada queda com a duração em `quedas.json` e avisa
  ao cair e ao voltar (status, histórico e notificação). Desligado por
  padrão; liga na aba *Quedas*. Chave `monitor_conexao` no `config.json`.
- **UPnP** (`upnp.py`): lê as portas que o modem abriu para a internet por
  UPnP (SSDP + SOAP `GetGenericPortMappingEntry`). Só leitura.
- **Organização**: o alerta de aparelho novo e o monitor saíram do
  `app.py` para `watch_actions.py` (`WatchMixin`); `save`, `dump` e
  `load_selected` ganharam guarda para quando o modem desconecta no meio.
  Novos `pyproject.toml` (Ruff) e `.pylintrc`; imports ordenados; `type:
  ignore` nos módulos opcionais; mypy do CI cobre os módulos novos.
- Já existia e continua: o controle por horário (aba *Agendar*: bloquear e
  desbloquear aparelho).

## Versão 1.10.0 — alerta de aparelho novo e gerador de senha forte

- **Alerta de aparelho novo** (`device_alerts.py`, `DeviceWatcher`): o
  programa vigia a rede em segundo plano (daemon thread) e avisa quando
  aparece um MAC que ainda não é conhecido: um som (beep no Windows) e
  um popup listando os aparelhos novos (nome, IP e MAC), com os botões
  "Ver aparelhos" (abre a janela de aparelhos) e "Ignorar" (marca os
  MACs como conhecidos no histórico de aparelhos, para não avisar de
  novo). O aviso é registrado no histórico ("Aparelho novo") e aparece
  no relatório geral de atividades. O vigia nunca toca na interface a
  partir da thread: o aviso vai pela fila + `after()`, como as outras
  tarefas em segundo plano. O modem é tirado da varredura, para o
  vigia não avisar do próprio modem. Ligado por padrão (a cada 10
  minutos); dá para ligar, desligar e mudar o intervalo na janela
  "Aparência", e a escolha vale na hora, sem fechar o programa. O
  vigia para quando o programa fecha. Configuração em
  `config.json`, chave `alertas_novo_aparelho` (`enabled` /
  `interval_minutes`, de 1 a 1440). Correção encontrada pelo teste de
  fumaça: a varredura do vigia lia o IP do modem num `StringVar` do
  Tk a partir da thread do vigia (o que levanta `RuntimeError` e
  matava a varredura em silêncio); o IP agora é capturado na thread
  principal quando o vigia começa.
- **Gerador de senha forte** (`password_gen.py`): cria senhas com o
  módulo `secrets` (nunca com gerador comum), de 8 a 63 caracteres
  (limite do WPA2), com maiúsculas, minúsculas, números e símbolos à
  escolha, e mostra a força ("fraca", "média" ou "forte", com o mesmo
  critério do resto do programa). Botões "Gerar outra", "Copiar",
  "Mostrar QR" e "Usar esta senha". O botão "Gerar senha forte..."
  fica na janela do Modo simples (a 3ª linha da janela principal já
  pede 1078 px dos 1080 e não cabia mais um botão sem cortar o
  "Ocultar técnicos"); "Usar esta senha" só preenche o campo e chama
  a troca de senha que já existe (mesma confirmação, mesmo backup e
  mesma troca em segundo plano). A senha gerada nunca vai para log
  nem para arquivo.
- **Testes**: os módulos já vinham testados (`tests/test_device_alerts.py`
  e `tests/test_password_gen.py`); a integração foi conferida pela suíte
  completa e pelas capturas da janela principal e do gerador.

## Versão 1.9.0 — histórico de velocidade com gráfico

- **Histórico de velocidade** (`speed_history.py`): cada teste de
  velocidade feito no diagnóstico é guardado automaticamente em
  `velocidade_historico.json` na pasta de dados do usuário (data/hora,
  download, upload e latência). Guarda no máximo as últimas 500
  medições ou 90 dias, o que for menor. A janela "Histórico de
  velocidade" mostra o gráfico de linhas (download azul, upload verde,
  grade leve, datas no eixo, legenda), com filtro de período (7, 30, 90
  dias ou tudo) e resumo com média, mínima e máxima de download e
  upload e latência média. Botões "Medir agora" (mede em thread e já
  grava o resultado), "Limpar histórico" (com confirmação) e "Fechar".
  Sem medição não há ponto no gráfico — nada é inventado. Respeita o
  tema claro/escuro.
- **Onde fica**: o botão "Histórico de velocidade" está na janela de
  diagnóstico (segunda linha, porque os 5 botões da primeira já pedem
  ~720 px) e também na 3ª linha da janela principal, com o rótulo
  curto "Velocidade" — o rótulo comprido não cabia (a janela pedia
  1146 px e cortava o "Ocultar técnicos"); o curto cabe, como os
  outros encurtados da 1.8.0. Abre sempre, mesmo desconectado, porque
  lê só o arquivo local.
- **Testes**: 13 novos em `tests/test_speed_history.py` (gravar e ler,
  arquivo corrompido, limite de 500 e de 90 dias, média/mín/máx,
  filtro por período, pontos do gráfico dentro do canvas, janela
  vazia e com medições). Correção encontrada pelos testes: no
  `chart_points` faltava o `for i in range(n)` ao calcular os x.

## Versão 1.8.0 — mapa gráfico de rede e relatório geral de atividades

Dois botões novos na 2ª linha da janela principal (ao lado de
"Aparelhos" e "Histórico"):

- **Mapa da rede** (`network_map.py`): desenha o modem no centro e
  os aparelhos ao redor, com uma cor por tipo (celular, computador,
  TV, impressora, câmera, videogame...), linhas ligando cada aparelho
  ao modem e legenda. Clicar num aparelho abre os detalhes (nome,
  IP, MAC, fabricante, tipo, primeira e última vez visto). O botão
  "Atualizar" refaz a varredura sem travar a janela. O mapa usa a
  lista que `netscan`/`devices` já calculam — nada é inventado e
  nenhuma senha passa por ali. O aparelho com o IP do modem não
  aparece duas vezes (ele já é o nó do centro). Funciona mesmo sem
  conectar no modem: sem lista, a janela procura os aparelhos
  sozinha. Correção feita ao fotografar: o IP do modem era desenhado
  dentro do círculo e saía cortado — agora fica abaixo dele.
- **Relatório** (`activity_report.py`): junta num só lugar o que o
  programa já registrava em arquivos separados — o histórico de
  alterações (`historico.json`, com as execuções de agendamento) e o
  histórico de aparelhos (`devices.json`). Filtro por período (hoje,
  7 dias, 30 dias, tudo) e por tipo, contadores no topo e exportação
  em HTML ou CSV. Não mostra senha (detalhes com senha são
  mascarados), IP WAN, chave de Wi-Fi nem número de série. Abre
  sempre, mesmo desconectado, porque lê só arquivos locais.

Layout: a janela foi de 980 para **1080 px de largura** (a altura
continua 760) para a 2ª linha caber com 9 botões; os rótulos "QR
Code do Wi-Fi", "Agendar Wi-Fi" e "Diagnóstico e segurança" foram
encurtados para "QR do Wi-Fi", "Agendar" e "Diagnóstico". A janela
foi fotografada nos dois temas e as 3 linhas de botões aparecem
inteiras. Limite conhecido: com fonte 12 a 2ª linha pode pedir mais
largura que a janela — basta alargar a janela (ela é
redimensionável); com fonte 10, que é o padrão, cabe com folga.

Testes: 165 no total, todos passando aqui (9 pulados sem display) —
os módulos novos trouxeram testes próprios (`test_network_map`,
`test_activity_report`).

## Versão 1.7.0 — unificação das duas linhas 1.6.0

A versão enviada pelo Paulo era uma 1.6.0 paralela, feita sobre a
1.5.0, com um pacote grande de recursos novos — e sem boa parte do
que tinha na 1.6.0 entregue (histórico, agendamento com o programa
fechado, instalador completo, ícone, 3 drivers novos, janela Sobre).
A 1.7.0 junta as duas: base 1.6.0 + tudo o que a versão enviada
trazia de novo, com os problemas graves corrigidos.

O que veio da versão enviada e ficou:
- Aparelhos: fabricante pelo MAC (OUI), tipo, apelidos, aparelhos
  "meus"/novos com alerta, portas abertas, exportar CSV/HTML e
  atualização automática da lista.
- Diagnóstico e segurança: testes de rede, velocidade (Cloudflare),
  auditoria de segurança do modem, reinício com espera e relatório
  HTML (sem senha nem serial; contém IP WAN e MACs dos aparelhos,
  então cuidado ao compartilhar o arquivo).
- Backups: gerenciador com lista/excluir, "Desfazer última
  alteração", resumo de diferenças antes de salvar e validação de
  SSID/senha. Os backups novos abrem na versão antiga e vice-versa.
- Conexões salvas (nome, perfil, IP, usuário) com "Lembrar senha"
  opcional no Gerenciador de Credenciais do Windows (keyring).
- Segurança: o modem só aceita URLs da rede local; perfis JSON com
  IP público ou URL externa são recusados.
- Verificação de atualização pelo GitHub Releases (só consulta e
  abre a página; não baixa nem executa nada).
- 15 perfis novos em JSON na pasta "perfis": Linksys, Netgear,
  Tenda, Zyxel, Huawei roteador e ONT, Intelbras ONU, TP-Link
  antigo e novo, entre outros. A lista agora tem 27 perfis
  (12 embutidos + 15 JSON); só o Vivo é verificado.
- Aparência: tamanho da letra (8–16) na janela "Aparência", junto
  com o tema; o tamanho agora vale de verdade para os estilos ttk
  e para os widgets tk (antes só valia para a aba de texto).
- Boas-vindas, modo convidado, log com rotação, agendamento de
  bloqueio/desbloqueio de aparelho e `app.py` dividido em módulos
  menores (`settings_store`, `connections`, `backup_actions`).

O que se manteve da 1.6.0: instalador (Inno Setup 6), ícone,
modo escuro, janela "Sobre", histórico de alterações, agendamento
com o programa fechado (`--run-schedules-once` + Agendador do
Windows), drivers Multilaser, Mercusys e Intelbras Action, e o
desempate do fingerprint por número de modelo.

Correções dos problemas graves encontrados na análise da versão
enviada:
- Drivers de marca no .exe: os 7 módulos de marca
  (`drivers.tplink`, `tplink_new`, `dlink`, `technicolor`,
  `huawei`, `zte`, `nokia`) agora estão em `hiddenimports` no
  `.spec` — antes eles só entravam por import dinâmico e o
  PyInstaller não os via, então o .exe perdia todos os drivers
  de marca e caía no genérico em silêncio. (O defeito já existia
  no spec da 1.6.0 e foi corrigido junto.)
- Trava de URL local: `_external_target()` agora recusa também
  domínio público sem esquema (ex.: `mwlogin.net`), e
  `_check_local()` não confia mais em `self.host` quando ele não
  é um IP local — antes, um perfil JSON malicioso podia mandar
  usuário e senha para fora da rede local.
- Perfil do Intelbras Action: `perfis/intelbras-roteador.json`
  voltou a `verified: false` e `login_kind: "auto"` (o Action usa
  painel HTML, não a API do GF1200) e o driver
  `intelbras-action` está de volta no pacote.
- Fingerprint: o desempate por número de modelo está de volta
  (`RG 1200` ganha de `intelbras`), e `tplink-novo.json` agora
  aponta para o driver certo (`"driver": "tplink-new"`).
- "Lembrar senha" funciona na distribuição: `keyring` saiu do
  comentário no `requirements.txt` e entrou em `hiddenimports`
  (no Windows o backend precisa de `pywin32`); desmarcar a
  opção agora apaga a senha guardada.
- Versão unificada: `app.py`, spec, requirements, LEIAME e
  instalador dizem 1.7.0; o `installer.iss` da versão enviada
  (que criaria uma segunda instalação lado a lado) não foi usado.

Testes: vieram da versão enviada `test_backup`, `test_devices`,
`test_integration` (com modem falso), `test_security`,
`test_summary_report` e `test_updater`. Dois testes da 1.6.0
foram corrigidos, não apagados: `test_drivers` e
`test_more_drivers` contavam 12 perfis no total, mas agora são
27 — passaram a contar só os 12 embutidos (os JSONs são
contados à parte).

# Configurador Gráfico do Modem — versão 1.1.0

## Bugs corrigidos (todos confirmados antes com teste)

- `modem.py`: `<textarea>` perdia o conteúdo e `<select>` sem opção marcada
  enviava vazio em vez da primeira opção. O rótulo de um campo também podia
  vazar de um formulário para o outro. Tudo corrigido e coberto por teste.
- `app.py`: "Salvar alterações" só enviava o primeiro formulário da página.
  Agora envia todos os formulários alterados, em sequência, e diz qual
  falhou e quantos já foram enviados se algo der errado no meio.
- `intelbras.py`: `info()`, `wifi()` e `daily_reboot()` quebravam com
  `KeyError` se a API devolvesse um dicionário em vez de lista, ou um campo
  faltando. Agora aceitam lista ou dicionário e usam valores padrão.
- `intelbras.py`: se a senha do Wi-Fi não decodificasse, o programa gravava
  senha vazia por cima dela. Agora a senha original codificada é mantida
  quando não há senha nova — a senha nunca é apagada por engano.
- `intelbras.py`: `apply()` engolia qualquer erro. Agora só ignora queda de
  rede ao aplicar (Wi-Fi cai mesmo); erro 401 e recusa do modem aparecem.
- `modem.py`: SSID/senha com emoji ou caractere fora do latin-1 estourava
  `UnicodeEncodeError`. Agora tenta latin-1 e cai para utf-8; POST e GET
  usam a mesma codificação. `submit()` não cria mais `?` duplo na URL.
- `modem.py`: a detecção devolvia o primeiro endereço que respondesse como
  genérico, sem checar os demais. Agora procura a assinatura em todos os
  endereços primeiro; só depois aceita o genérico.
- `app.py`: o botão "Exportar HTML" gravava senhas e seriais. Agora passa
  por `sanitize_html()`, igual ao `exportar.py`, e avisa que foram removidos.
- `app.py`: o botão de exportar ficava desativado para sempre depois de
  abrir uma página Intelbras. Agora reflete o tipo do modem a cada página.

## Melhorias

- **Restaurar backup:** botão novo "Restaurar backup...". Backup genérico
  preenche os campos da página (senha `***` é pulada); backup Intelbras
  restaura nome, ativação e visibilidade mantendo a senha atual, e avisa
  que a senha não foi restaurada (o backup não guarda senhas).
- **Backup que não quebra o programa:** se a pasta de backups não puder ser
  gravada (ex.: `Program Files`), o programa usa `%APPDATA%` e avisa no
  status, em vez de travar. O salvamento continua mesmo sem backup.
- **Perfil Intelbras embutido:** o GF1200 já vem no programa
  (experimental até ser confirmado num aparelho real). Não precisa mais
  criar JSON só para ele.
- **Perfis:** arquivo `.json` inválido é ignorado com o motivo registrado
  no log, em vez de sumir em silêncio. `perfis/exemplo.json.txt` agora
  existe de verdade e documenta todos os campos, incluindo `intelbras`.
- **QR Code:** WPA2 (padrão) e WPA3, além de WPA, WEP e rede aberta.
  Senha WPA com menos de 8 caracteres mostra aviso em vez de um QR
  que nenhum celular aceitaria. A folha de impressão não abre o diálogo
  de imprimir sozinha; só quando se clica em Imprimir.
- **Rede local:** a varredura usa a máscara real da rede (não só /24),
  entende o `arp` do Windows e do Linux, tem botão "Parar" e limite de
  1024 endereços.
- **Aplicativo:** campo de busca no menu, validação do IP antes de
  conectar, tela de aparelhos com rolagem, valores vazios aparecem como
  "(não informado)", log em `configurador.log` (sem senhas) e versão
  1.1.0 no título da janela.
- **Estabilidade:** as threads de rede não chamam mais `after()` do
  Tkinter diretamente; usam fila e o loop principal consome os resultados.
- **Build:** `ConfiguradorModem.spec` novo (PyInstaller 6, onedir, com a
  pasta `perfis` incluída), `gerar_executavel.bat` e `Iniciar.bat`
  reescritos (só instalam o `qrcode` se faltar; mostram o erro em vez de
  escondê-lo). `requirements.txt` com versão fixada (`qrcode==7.4.2`).
- **Testes:** `tests/test_configurador.py` (18 testes, sem modem real).
  Rode: `python -m unittest discover -s tests -v`

## O que ainda precisa ser testado no Windows (não dá para testar aqui)

- Gerar o `.exe` com `gerar_executavel.bat` e abrir o programa.
- Conectar num Askey RTF8225VW e num Intelbras GF1200 de verdade e salvar
  uma alteração de Wi-Fi (o GF1200 continua marcado como experimental até
  essa confirmação).
- A detecção automática na rede real (aqui só foi testada com respostas
  simuladas).
- Se algum passo falhar, copie o erro e envie: é a continuação deste mesmo
  trabalho, não um problema novo.

## Segurança — o que mudou e o que continua valendo

- Mudou: exportação de HTML sem senhas/seriais, backup que não guarda
  senhas, salt do Intelbras gerado com `secrets` em vez de `random`.
- Continua valendo: o programa fala HTTP com o modem na rede local, e o
  XOR do Askey / o embaralhamento do Intelbras são ofuscação, não
  criptografia. Use só na sua própria rede e troque a senha padrão.

## Versão 1.2.0 — janela mais bonita (só visual, nada muda no funcionamento)

- Novo `ui_style.py`: um só lugar com as cores, fontes e estilos de todas
  as janelas — tema "clam", faixa azul no topo com título e subtítulo,
  cartões brancos com borda suave, fundo cinza claro e botões com cor:
  "Conectar" e "Salvar" em azul, "Sair do modem" e "Reiniciar" em vermelho.
- Janela principal maior (980x680), menu com rolagem e busca, abas com a
  aba ativa em destaque, área de configurações branca e barra de status
  cinza em vez de "afundada".
- Janelas de QR Code, aparelhos na rede e telas do Intelbras usam o mesmo
  visual; as redes Wi-Fi viram cartões com o nome da banda no título.
- Fonte Segoe UI no Windows (a fonte do próprio Windows); nos outros
  sistemas, a fonte padrão. Nada foi mudado em como o programa funciona:
  os testes anteriores continuam passando.
- Corrigido de quebra: a barra de botões ficava fora da janela (a aba de
  texto pedia 24 linhas de altura) e o botão "Aparelhos na rede" ficava
  esmagado. A aba agora pede 10 linhas, a janela é 980x700 e os rótulos
  da barra foram encurtados ("Exportar HTML", "Aparelhos"). A barra e o
  status "Desconectado." aparecem inteiros. Também sumiu o erro no
  console ao fechar a janela (o _poll_jobs tentava reagendar depois
  de destruída).

## Versão 1.3.0 — base de drivers e modems comuns do Brasil

- Novo pacote `drivers/`: `base.py` (`RouterDriver`, a interface que
  todo driver segue), `registry.py` (`register` / `get_driver` /
  `fingerprint`) e um driver por marca. Adicionar uma marca nova agora
  é criar um arquivo e registrar o nome — veja `drivers/COMO_CRIAR.md`.
  O Vivo e o Intelbras continuam funcionando como antes.
- Detecção melhor: além da assinatura do perfil, o programa usa o
  fingerprint (textos da página inicial e cabeçalho `Server`) para
  escolher o driver certo sem o usuário precisar escolher.
- HTTPS: o perfil pode ter `scheme` `"http"`, `"https"` ou `"auto"`
  (tenta https e cai para http). Para https o programa aceita o
  certificado autoassinado do modem, que só vale na rede local.
- Perfis novos, todos experimentais até serem confirmados num aparelho
  real: TP-Link Archer C6/C7/A7/AX10, D-Link DIR-615/841/842,
  Technicolor/Sagemcom da Claro (TC7210, TG1692A, F@st 3890), Huawei
  EchoLife HG8245/EG8145V5, ZTE ZXHN F660/F670/F680 e Nokia ONT
  G-140W/G-2426. A lista agora tem 9 perfis; só o Vivo é verificado.
- TP-Link novo: a interface com login criptografado (AES+RSA, POST
  /cgi/login) NÃO tem suporte nesta versão — e o programa avisa isso
  com uma mensagem clara, em vez de falhar sem explicar. O Archer
  antigo, com interface HTML, funciona pelo caminho genérico.
- Testes: 9 testes novos em `tests/test_drivers.py` (registro,
  fingerprint, dispatch, perfis, TP-Link novo/antigo). Total: 29
  testes, 28 passando aqui e 1 pulado sem display. A janela foi
  reaberta e fotografada com os 9 perfis na lista.
- Limite honesto: nem todo modem do mercado entra — os que só
  funcionam por aplicativo, têm captcha ou login criptografado sem
  documentação pública continuam fora. Cada driver novo precisa de
  teste num aparelho real para deixar de ser experimental.

## Versão 1.4.0 — botão "Procurar modem"

- Novo botão "Procurar modem" no lugar do antigo "Detectar modem":
  abre uma janela que varre os endereços mais comuns (o gateway da
  rede atual primeiro, depois 192.168.0.1, 192.168.1.1, 192.168.15.1,
  192.168.100.1, 10.0.0.1 e outros), identifica o modelo de cada um
  que responde (assinatura ou fingerprint) e mostra a lista. É só
  escolher um e clicar em "Usar este modem" (ou clicar duas vezes) —
  o programa já preenche o IP e o perfil. Modems que respondem mas
  não são identificados aparecem no fim da lista, com o perfil
  genérico. A janela tem botão Parar e "Procurar de novo".
- A varredura é paralela (até 8 endereços ao mesmo tempo): com o
  tempo limite de 3 s por endereço, os 10 endereços levam ~3-4 s,
  não 30 s. O botão antigo, que só devolvia o primeiro que achava,
  virou `modem.detect()` por dentro, sem mudar o comportamento.
- Testes: 5 testes novos em `tests/test_find_modem.py` (ordem dos
  resultados, nenhum responde, progresso/parada, detect, lista de
  candidatos). Total: 34 testes, 33 passando aqui e 1 pulado sem
  display. A janela foi fotografada com 2 modems simulados; a foto
  pegou o texto e os botões cortados, e a altura foi corrigida.

## Versão 1.5.0 — TP-Link novo, Modo Simples, bloqueio e agendamento

- TP-Link Archer novo (login criptografado): driver novo
  (`drivers/tplink_new.py`) usando a biblioteca `tplinkrouterc6u`
  5.12.2. O perfil TP-Link continua um só — o programa escolhe
  sozinho entre o Archer antigo (HTML) e o novo. Sem a biblioteca,
  o erro diz o que instalar (`pip install tplinkrouterc6u` ou o
  Iniciar.bat, que já instala). O novo conecta, lista redes
  (ligar/desligar), aparelhos, modelo/firmware e reinicia. Limite
  da biblioteca, não do programa: trocar o nome e a senha do Wi-Fi
  não dá por ela — continua pela página do modem no navegador, e o
  programa avisa isso em vez de fingir que gravou. Alguns modelos
  (ex.: C5400X) pedem a "web encrypted password" e o login explica
  o passo a passo.
- Modo Simples: botão novo na barra inferior, ativo depois de
  conectar. Janela com letras grandes e só o essencial: nome e
  senha do Wi-Fi (mostrar/esconder), trocar a senha (com
  confirmação e QR novo), reiniciar o modem e QR Code. Faz backup
  antes de trocar. No Intelbras troca só a primeira rede (2,4 GHz);
  no genérico lê a página do Wi-Fi; se não reconhecer, avisa e
  manda usar o menu normal.
- Bloquear aparelho: na janela "Aparelhos", botões Bloquear (com
  confirmação) e Desbloquear, ativos só com aparelho selecionado e
  modem conectado. Funciona nos modems genéricos cuja página de
  filtro MAC tenha formulário com campo de MAC; no Intelbras a API
  não tem bloqueio e o programa diz isso. Desbloquear pelo programa
  não tem caminho seguro — é para remover na página do modem.
- Agendar Wi-Fi: botão novo "Agendar Wi-Fi" abre a janela de
  agendamentos (ligar/desligar o Wi-Fi, reiniciar; horário e dias
  da semana; ativo/inativo), guardados em `agendamentos.json`.
  Funciona no Intelbras (API) e no genérico com campo de
  ligar/desligar; o programa precisa estar aberto na hora agendada
  (tenta de novo por 15 min se abrir atrasado).
- Testes: 49 testes novos (TP-Link novo, Modo Simples, agendamento
  e bloqueio). Total: 83 testes, 82 passando aqui e 1 pulado sem
  display. Janelas fotografadas (agendar e aparelhos) e a janela
  principal reaberta com os botões novos.
- Correção encontrada pela foto da janela principal: com 9 botões,
  a barra inferior estourava os 980 px e os botões "Agendar Wi-Fi"
  e "Modo simples" sumiam cortados. A barra agora tem duas linhas
  (QR, Aparelhos, Agendar e Modo simples embaixo).

## Versão 1.6.0 — instalador, mais modems, modo escuro e histórico

- Instalador de verdade (Inno Setup 6): `ConfiguradorModem.iss` +
  `gerar_instalador.bat` (gera o .exe e o instalador
  `dist\Instalador\ConfiguradorModem-1.6.0-Setup.exe`), atalhos no
  Menu Iniciar e na Área de Trabalho, desinstalador, instalação
  sem pedir administrador. Ícone próprio (`icone.ico`, 6 tamanhos),
  agora também no .exe. As flags do .iss foram conferidas na
  documentação oficial do Inno Setup antes de escrever — nenhuma
  flag inválida (a `Flags: checked` que quebrou o instalador do
  dominó não existe em [Tasks]). Precisa do Inno Setup 6 no PC;
  sem ele, o .bat gera só o .exe avulso e explica o que falta.
- Mais 3 modems, todos experimentais: Multilaser RE163, Mercusys
  MW301R e Intelbras Action RG 1200 / RF 1200 (um perfil só, mesma
  interface). A lista agora tem 12 perfis; só o Vivo é verificado.
  Correção junto: o fingerprint agora desempata pelo número do
  modelo, para o Action não ser confundido com o GF1200. Aviso: o
  painel atual do Mercusys é dirigido por JavaScript, então o
  login genérico pode não funcionar nele.
- Modo escuro: botão "Modo escuro" (vira "Modo claro" no escuro),
  tema completo nas duas variantes, escolha guardada em
  config.json, todas as janelas respeitam o tema (o QR fica branco
  de propósito, para o celular ler). Botão "Sobre" com versão,
  créditos e o aviso de usar só na própria rede.
- Histórico: botão "Histórico" com tudo o que foi alterado no
  modem (data/hora, ação, detalhe), sem nunca gravar senha (máx.
  500 eventos). Agendamento com o programa fechado: modo
  `--run-schedules-once` + botões na janela de agendamentos para
  instalar/remover a tarefa no Agendador do Windows (só Windows;
  a senha fica guardada num .bat em texto legível, com aviso na
  janela — só use no computador pessoal).
- Testes: 32 testes novos. Total: 115 testes, 110 passando aqui e
  5 pulados sem display. Janelas fotografadas nos dois temas.
- Ainda sem teste no Windows: o instalador, o agendamento fechado
  e os 3 modems novos só podem ser confirmados no PC e num
  aparelho real.
