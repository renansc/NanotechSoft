# NanotechSoft

Portal Flask + MySQL para centralizar apps instalados dinamicamente.

## SPED Fiscal

O modulo **SPED Fiscal** processa arquivos EFD ICMS/IPI em TXT no navegador e
persiste no servidor somente a base analitica resultante, com painel multianual,
registros detalhados, comparativo, transacoes, tributos e agrupamentos. O TXT nao
e armazenado nem incluido no deploy; o resumo dos itens de entrada C170 pode ser sincronizado com o Custo do produto,
mediante acesso `riob:custo_produto`. O perfil Rio Branco contrata o app e cada tarefa possui recurso
proprio em **Config > Usuarios e acessos**, sem concessao automatica. Consulte
[SPED Fiscal](apps/sped/README.md) para limites, persistencia e acessos.

## Plano de contas central

O Financeiro possui em **Config > Plano de contas e amarrações** um cadastro
hierárquico único para integrar contas e categorias financeiras, favorecidos,
grupos/produtos de estoque e fornecedores. Os itens sem conta aparecem como
pendentes para uso contábil. O recurso de acesso é
`financeiro:contabilidade`; detalhes técnicos e APIs estão em
[Financeiro](apps/financeiro/README.md#plano-de-contas-e-amarrações).

## Acesso inicial

Gestao > Tecnologia > Rede inclui busca manual de dispositivos online nao
cadastrados, em popup com IP, MAC e nome, sem adiciona-los ao monitoramento.
O recurso `tecnologia:rede_scan` e liberado em Config > Usuarios e acessos junto
ao acesso a Rede. A varredura nao funciona no Render somente leitura.
Escopo e limitacoes: [Tecnologia](apps/tecnologia/README.md#gestao--rede).

- Usuario: `admin`
- Senha: `admin`

No primeiro acesso o sistema cria o banco `notechsoft`, as tabelas base e o usuario admin.

## Rodar localmente

```bash
cd NanotechSoft
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```

Abra `http://127.0.0.1:5600`. Na rede local, o portal tambem fica disponivel
em `https://192.168.200.254` pela porta `443`; instale primeiro a CA interna
oferecida em **NanoStore > Configuracao > HTTPS e camera** para liberar a camera
do celular em um contexto seguro.

## Banco com Docker

```bash
cd NanotechSoft
cp .env.example .env
docker compose up -d mysql
```

Esse compose publica o MySQL do portal na porta `3307`, para nao conflitar com
um MySQL local padrao.

Dentro da rede Docker, o portal acessa:

- MySQL do portal: `mysql:3306`.

`NS_DB_BUFFER_POOL_SIZE` dimensiona o cache de paginas do MariaDB local ao
criar o container (padrao conservador: `128M`). O Rio Branco, com 32 GB de RAM,
usa `2G` no ambiente local. Nao copiar esse dimensionamento automaticamente
para outros clientes. `up.sh`/`update.sh` preservam o banco existente e nao
aplicam ajustes globais de memoria. No MariaDB 10.11.16, aumentar alem de
`innodb_buffer_pool_size_max` exige configurar a inicializacao e reiniciar o
banco numa operacao separada; nao restaura nem movimenta dados.

Os relatorios de vendas anual/mensal foram otimizados para reduzir leitura de
itens e consultas repetidas, preservando os calculos e o recurso `riob:vendas`
em Config > Usuarios e acessos. Veja o
[diagnostico e validacao](docs/DIAGNOSTICO_DESEMPENHO_RELATORIOS_2026-09-24.md).

Os relatorios de vendas compartilham cabecalho RioB/CLT/Autonomos, submenu e
arquivo na mesma linha, e intervalo de datas inclusivo em todas as abas.
Bonificacoes e Vendas Diario mantem os totais ao lado do submenu; no PC, datas,
acoes e filtros ocupam uma unica linha. Seus indicadores ficam em uma linha
acima da tabela e nao repetem o periodo ja informado nas datas.
Grupos de embalagem dispensa os totais RioB/CLT/Autonomos e o seletor de mes:
usa datas, selecao de um ou mais vendedores e PDV na mesma linha no PC, com
Atualizar e Limpar filtros.
Resumo por Faixa ocupa a largura, seguido do Resumo do periodo. Selecionar
um ou mais vendedores libera Ver PDVs, com lista e detalhe somente em popup.
Os botoes Vendedores e Grupos permitem marcar, respectivamente, quais
vendedores e embalagens entram nos calculos,
inclusive excluir os retornaveis individualmente. Neste relatorio, Astuba
integra PET 2L e Agua conta como um unico grupo.
Balcao/Outros ficam fora dos calculos; Astuba 2L tem grupo de preco separado
(nos precos e variacoes; no mix de embalagens, integra PET 2L).
Os tres autonomos anteriores foram preservados. Relatorios > RioB > Vendas
concentra as cinco abas, sem atalhos duplicados para Diario e Anual. A aba
Vendas Diario inclui consulta por dia/vendedor com o mesmo cabecalho compacto e
filtros de periodo; o dashboard
diario fica restrito ao mes corrente (America/Sao_Paulo).
O recurso continua `riob:vendas`, com bloqueios individuais para cada atalho.
Detalhes em [API de vendas](apps/riob/source/docs/API_E_DADOS.md#51-vendas-e-cache-de-importacao).
Desde 20/10/2026, vendas e relatorios usam exclusivamente `SELLOUT_D.CSV`,
unificando IND3 e INDB em uma carga atomica com datas reais. As leituras sao
cumulativas dentro do mes: recortes quinzenais nao apagam dados anteriores, e
uma origem sem registros nao bloqueia a outra quando seu cabecalho e valido;
as duas origens vazias continuam bloqueadas. As
duplicidades ficam em Import / Importar SELLOUT para confirmar ou rejeitar com
auditoria por carga; o operador pode rejeitar todas as duplicidades em lote,
enquanto outros tipos de pendencia continuam com decisao individual. O mesmo
conjunto alimenta consultas diarias, mensais e anuais. `SELLOUT_M`, TXT e PDF nao fazem
mais parte da importacao de Vendas Diario; dados historicos ja gravados sao
preservados, mas nao recebem novas cargas por esses formatos.
Veja [SELLOUT automatico](apps/riob/source/docs/SELLOUT_AUTOMATICO.md).

De fora do Docker, use:

- MySQL do portal: `127.0.0.1:3307`.

Com o banco do compose, mantenha `NS_DB_PORT=3307` no `.env`.

## Arquivos de ambiente

O app carrega as variaveis nesta ordem:

- `NANOTECH_ENV_FILE`, quando essa variavel aponta para um arquivo.
- `.env`, se existir.
- `.env_local`, se nao existir `.env`.

No Git ficam as configuracoes versionadas: `.env.example`/`docker-compose.yml`
para uso local e `render.yaml` para o Render. Use `.env_local` apenas para
valores reais da sua maquina; esse arquivo fica ignorado pelo Git para evitar
vazamento de senha.

Para rodar local explicitamente:

```bash
NANOTECH_ENV_FILE=.env_local python app.py
```

No Render, use o `render.yaml`; as variaveis `NS_DB_*` devem apontar para o
cache AlwaysData com um usuario que possua somente `SELECT`.

## Deploy no Render

A branch `main` contem tambem a configuracao externa. O `render.yaml` define o
Web Service:

- `nanotechsoft`: web service Docker do portal.

No Render, importe o Blueprint a partir da branch `main`. Criar apenas um
Web Service manual exige a configuracao equivalente das variaveis no painel.

O perfil do Blueprint e fixo em `CLIENTE_DEPLOY_ID=cloud`,
`NS_DEPLOY_MODE=cloud-readonly`, `NS_READ_ONLY=1` e
`NS_CACHE_PROVIDER=alwaysdata`. Nesse modo:

- o Render nao acessa bancos, URLs ou APIs locais pela Tailscale;
- o Render nao inicia RioB nem outros servicos operacionais locais;
- toda requisicao de negocio `POST`, `PUT`, `PATCH` ou `DELETE` e recusada;
- apenas login/logout de sessao sao aceitos por `POST`;
- o startup nao cria banco, nao aplica schema e nao semeia registros;
- o modulo Tecnologia consulta o cache, mas nao inicia coletores;
- `NS_DB_*` usa a credencial de leitura do cache AlwaysData.
- o PACS aparece como atalho externo definido por `LABORATORIO_PACS_URL`;
  o Render nao encaminha requisicoes nem recebe dados do PACS por esse atalho.

Como defesa adicional, `RENDER=true`, fornecido automaticamente pela
plataforma, força o contrato `cloud` e o modo somente leitura mesmo em um
serviço antigo criado fora do Blueprint.

Cada cliente continua sendo a fonte oficial dos proprios dados. Um processo
separado no cliente envia snapshots autorizados ao AlwaysData no sentido unico
`local -> cache`. Esse processo nao faz parte de `up.sh` nem `update.sh`.
Consulte `docs/METODOLOGIA_DEPLOYS_CACHE_NUVEM.md` para configuracao, seguranca,
retencao e contingencia.

### Validacao obrigatoria do Render somente leitura

Antes de considerar uma alteracao concluida:

1. confirme que o commit esperado esta em `origin/main`;
2. confirme no Render que esse mesmo commit terminou o deploy;
3. teste `/healthz`, `/healthz/database` e `/healthz/cache` pela URL publica;
4. confirme que uma requisicao de escrita retorna `403` com
   `code=cloud_read_only`;
5. confirme, somente com consultas de leitura, que o cache contem os registros
   esperados e que `syncedAt` esta dentro da janela configurada;
6. trate backup, restore ou sincronizacao de dados como operacao separada,
   explicitamente autorizada e nunca como efeito colateral do deploy.

Um `200` em `/healthz` comprova apenas que o portal esta respondendo.
`/healthz/cache` valida a existencia e a atualidade registrada dos datasets.

Configure o servidor MySQL unico no Web Service do Render com estas variaveis:

- `NS_DB_HOST`
- `NS_DB_PORT`
- `NS_DB_USER`
- `NS_DB_PASSWORD`
- `NS_DB_NAME`

O usuario definido em `NS_DB_USER` no Render deve receber apenas permissao de
leitura. A credencial de escrita usada pelo sincronizador local e diferente e
nunca deve ser configurada no Render.

### Backup JSON pelo navegador

A tela `Config` possui um painel `Backup do portal` para administradores. Ele
exporta todas as tabelas do banco principal para um arquivo JSON e permite
importar esse JSON de volta para o MySQL atual.

Esse recurso existe somente nos ambientes locais gravaveis. No Render, a
importacao e bloqueada pelo modo somente leitura. Em ambiente local, baixe o
backup antes de redeploys ou trocas de banco, guarde o arquivo em um local
externo como Google Drive e importe quando precisar reconstruir os dados.
Ele nao substitui o MySQL em tempo de execucao; a aplicacao ainda precisa estar
conectada a um banco MySQL/MariaDB para abrir e para restaurar o arquivo.

## Scripts operacionais

Os quatro comandos operacionais canônicos ficam na raiz:

```bash
./up.sh
./down.sh
./update.sh
./git-safe-push.sh -m "mensagem do commit"
```

- `./up.sh` reconstrói e sobe os serviços habilitados no perfil, preservando bancos e volumes.
- `./down.sh` para os serviços do perfil sem parar, restaurar ou sincronizar bancos.
- `./update.sh` atualiza o código e recria somente as aplicações habilitadas, sem operar bancos.
- `./git-safe-push.sh` bloqueia arquivos sensíveis/runtime, valida o perfil, cria o commit e envia a branch atual para `origin`.

Os quatro comandos leem o ambiente deste checkout na ordem
`NANOTECH_ENV_FILE` (quando informado), `.env`, `.env_local`. Variaveis exportadas
no terminal prevalecem; o mesmo arquivo e passado ao Compose. Cada cliente
mantem seu checkout, arquivo de ambiente, bancos e volumes. Perfil, cliente e
modo divergentes sao bloqueados antes de operar servicos, inclusive quando o
portal existente pertence a outro cliente. Os nomes atuais de projetos,
containers e volumes sao preservados; nao se cria uma stack por cliente no
mesmo diretorio. O fallback legado sem configuracao continua `rio-branco`.

O perfil Render publica pelo `render.yaml`; `up.sh`, `down.sh` e `update.sh`
nao operam Docker local nesse perfil. O Git seguro valida e envia somente o
codigo no Render. Nos perfis locais, `up.sh` inicia o banco com `--no-recreate`,
`down.sh` para apenas as aplicacoes e `update.sh` nao opera bancos.

No Rio Branco, o servidor Windows das importacoes pode ficar indisponivel em
qualquer horario e nunca bloqueia `up.sh`, `update.sh` ou a validacao do Git.
A indisponibilidade gera aviso operacional, sem criar uma pasta local vazia. O
Compose monta somente o pai `/media` como leitura e com propagacao `rslave`,
mantendo o automount `/media/serverwin` visivel dentro do RioB assim que o
Windows voltar. Caminhos de importacao customizados fora de `/media/serverwin`
continuam obrigatorios para evitar mascarar configuracao incorreta.

O Open WebUI e um servico externo e nao faz parte desses comandos nem do deploy
canonico. Quando ele usa o Ollama opcional deste servidor, a API deve ser
publicada somente no IP Tailscale. Consulte
[Open WebUI em host externo](docs/OPEN_WEBUI_EXTERNO.md).
Publicar no Git nao atualiza automaticamente os demais clientes: cada deploy
aplica `./update.sh` em seu proprio ambiente e momento autorizado.

Com alteracoes de trabalhos diferentes no mesmo checkout, use
`./git-safe-push.sh --only CAMINHO -m "descricao" -y`, repetindo `--only` quando
necessario. Diretorios sao verificados arquivo a arquivo: bancos, uploads,
anexos, certificados e arquivos `.env` reais sao bloqueados mesmo em subpastas
ou quando ja estavam no stage. A validacao do Compose nao grava credenciais
expandidas em arquivo temporario.

Os perfis versionados ficam em `deploy/profiles.json`. Selecione um deles com
`NANOTECH_DEPLOY_PROFILE`: `nanotech`, `rio-branco`, `laboratorio`, `senhor` ou
`render`. O perfil define o cliente, se existe banco local e se a pilha RioB
deve ser operada; ele nao define credenciais.

A matriz global de componentes e ambientes fica em `deploy/ecosystem.json`.
Ela mantém o Portal neste repositório e referencia o PACS principal no
`renansc/RisPacsFull`, além de registrar o catálogo mínimo do Nanotech e a janela
de atualização do Senhor após 18h. Consulte
`docs/ECOSSISTEMA_DEPLOYS.md`.

As instalacoes independentes `linux-router/` e `router/` ficam fora do contexto
Docker do portal; suas configuracoes locais nao sao copiadas para a imagem.

Não existem scripts operacionais próprios dentro dos apps. Consulte
`docs/AI_RESEARCH_MANUAL.md` para os contratos completos e pressupostos
permanentes do projeto.

Os scripts detectam `docker compose`, `docker-compose` ou `podman compose`. Se o Docker CLI nao estiver disponivel no terminal atual, execute os scripts fora de sandboxes que nao exponham Docker, como alguns ambientes Flatpak, ou instale o plugin Compose.

Em um ambiente sem Docker CLI, o `./git-safe-push.sh` pula Compose/build/health automaticamente e ainda roda as validacoes de Python, manifests e clientes. Use `--skip-compose` quando quiser deixar esse pulo explicito. Use `--skip-whitespace` somente quando precisar ignorar `git diff --check`; por padrao, vendors minificados e binarios ja sao excluidos dessa checagem. Se faltarem dependencias Python locais, a validacao que importa `app.py` vira aviso; instale `requirements.txt` para checar tambem rotas e temas fora do container.

## Apps dinamicos

Os apps ficam dentro de `apps/`. Cada subpasta pode ter um `app.json`; tambem existe a tabela `installed_apps` para cadastro via banco.

**Gestao > Tecnologia > Rede** mostra os equipamentos por icone e nome. O popup
reune IPs, MACs informados pela coleta (ou pelo cache ARP do servidor quando
ausentes), consumo registrado no dia e velocidades
de upload/download da ultima amostra. O recurso `tecnologia:rede` aparece em
Config > Usuarios e acessos, sem concessao automatica. Periodo medido, dados
ausentes e limites dos contadores estao no [README de Tecnologia](apps/tecnologia/README.md#gestao--rede).
O cadastro de equipamento ativo verifica o MAC na primeira coleta e repete a
verificacao no monitoramento automatico, respeitando a permissao de cadastro.

O módulo **Tecnologia** monitora o link, o roteador, servidores, NVR, relógio
ponto e impressoras. Além de ICMP/TCP, mede download/upload do link e aceita
SNMP ou exporters Prometheus para CPU, memória, disco e rede. Mantém histórico
de 90 dias e oferece descoberta manual de impressoras e computadores
Windows/Linux por ICMP, NetBIOS e portas de serviço. Ao clicar em um equipamento,
um card apresenta as métricas e a identificação recebidas do exporter. Um mesmo
equipamento pode ter IP principal e endereços adicionais para cabo, Wi-Fi ou
Tailscale; a coleta escolhe automaticamente um caminho disponível. A coleta
começa quando o módulo é aberto. Queda ou velocidade baixa da internet e uso
acima de 90% de CPU, memória, disco ou capacidade de rede podem enviar alertas
por SMTP. Falhas do gateway também enviam e-mail; os demais equipamentos
internos ficam somente no painel. Por padrão, o remetente é uma conta
de e-mail já configurada no RioB e `TECH_ALERT_EMAIL_TO` define somente o
destinatário; a substituição opcional por `SMTP_*` fica documentada no README
do módulo. Consulte
`apps/tecnologia/README.md` para os limites do diagnóstico de Wi-Fi e a operação.
No Monitoramento de link, uma interface SNMP marcada como WAN/uplink mede o
consumo total da Internet, inclusive celulares sem cadastro; interfaces LAN/Wi-Fi
mostram separadamente o tráfego do lado interno. Sem essa fronteira configurada,
o painel informa que continua usando apenas a estimativa dos equipamentos com
agente. A parcela não atribuída não identifica IP: atribuição exata exige API do
roteador, NetFlow, sFlow ou IPFIX.
O mesmo módulo possui uma seção de backups externos: o portal configura
periodicidade e retenção, enquanto um agente instalado na máquina responsável
gera dumps MySQL/MariaDB e troca configurações e resultados em JSON. Essa rotina
é independente de `up.sh` e `update.sh`; senhas permanecem somente na máquina
executora. A instalação e o fluxo diário/semanal/mensal estão documentados no
README do módulo. Administradores podem usar **Forçar novo backup** diretamente
no monitoramento ou nos planos; a solicitação aguarda o agente e não mascara
falha de contato ou indisponibilidade do disco de destino.

O modulo **Impressoras** integra as filas do CUPS da maquina fisica, mostra
estado, usuario, documento, paginas, copias, data e hora e oferece uma fila
segura. O `cups-guard` configura a retencao padrao no servidor para arquivos
enviados pelo portal e trabalhos dos computadores clientes que usam o padrao da
fila; eles somente sao liberados quando o proprio usuario confirma a senha da
sessao. A senha nao e armazenada.
Em Configurar, administradores podem vincular usuarios informados pelo CUPS a
contas do portal quando o login do computador for diferente.
No Nanotech o modulo aparece como aplicativo e, no Rio Branco, como tarefas em
Workflow, Monitor, Relatorios e Configurar. Os recursos `fila`, `monitor`,
`historico` e `gerenciar` ficam em Config > Usuarios e acessos, sem concessao
automatica. Configuracao e limites: [Impressoras](apps/impressoras/README.md).

O módulo **Chamados** registra requisições e manutenções de TI, predial,
elétrica e outras áreas. Ele reutiliza os usuários do portal e os equipamentos
do módulo Tecnologia, mantém intervenções com tempo gasto, exige uma medida
resolutiva ao concluir e consulta casos semelhantes já resolvidos. Manuais,
links e anexos podem ser gerais ou vinculados a equipamento/chamado. A agenda
do módulo programa tarefas, reuniões, orçamentos e retornos com aviso por e-mail
usando o SMTP local. Os chamados ativos também são sincronizados em duas vias
com o Kanban do Conky: tarefas novas abrem chamados e mudanças entre Aberto,
Em atendimento e Aguardando atualizam os respectivos status. Os cadastros automáticos
de rede do Rio Branco são criados somente na primeira criacao da tabela de
equipamentos e no perfil `rio-branco`. Reinicios preservam exclusoes e mudancas
de IP, inclusive quando o cadastro fica vazio. Consulte
`apps/chamados/README.md` para o fluxo e as rotas.

Em **Relatórios > Chamados > Serviços prestados**, baixe PDF ou Excel com
todos os chamados ou só o selecionado, com uma linha por item do histórico. Libere `chamados:servicos` em
**Config > Usuários e acessos**.

Em hosts migrados de outro nome de projeto Compose, mantenha
`NOTECHSOFT_MYSQL_VOLUME_NAME` apontando para o volume MySQL existente. O update
nao recria o banco; essa configuracao evita que um futuro `up.sh` selecione um
volume vazio apenas por mudanca do nome do projeto.

O arquivo `clientes-modulos.json` define os clientes e quais modulos cada um possui. No deploy local, `NANOTECH_DEPLOY_PROFILE` seleciona tambem o `CLIENTE_DEPLOY_ID`; configuracoes divergentes sao bloqueadas. Cada ambiente continua usando seu proprio banco via `NS_DB_NAME`/credenciais, sem misturar dados entre clientes. Modulos com `status=externo` usam a URL indicada por `hrefEnv`, como `LABORATORIO_PACS_URL`, sem copiar seu codigo para este repositorio. Enquanto a URL estiver vazia, o card permanece visivel e informa que falta a configuracao do destino.

Se `CLIENTE_DEPLOY_ID` nao estiver configurado, o portal usa `apps_liberados.txt` como fallback local/legado.

Administradores tambem podem editar esse arquivo pela tela `Config`, ou pelas rotas:

- `GET /api/clientes-modulos`
- `GET /api/clientes-modulos/ativo`
- `POST /api/clientes-modulos/clientes`
- `PUT /api/clientes-modulos/clientes/<id>`
- `DELETE /api/clientes-modulos/clientes/<id>`

## Codigo dos apps

Esta plataforma nao deve depender de codigo em outros diretorios do servidor. O codigo de cada app deve ficar dentro da propria pasta do projeto:

- apps Flask/servicos: `apps/<app>/source`
- apps estaticos: `apps/<app>/source`
- Financeiro integrado: `apps/financeiro`
- RioB e modulos locais: `apps/riob/source`, `apps/riob-cameras/source`, `apps/riob-email/source`, `apps/riob-esxi/source` e `apps/riob-xml/source`

Excluir um app do contrato de um cliente apenas o desabilita naquele perfil; o
código global não deve ser apagado. A exceção é o PACS, mantido como componente
externo no repositório próprio do Laboratório.

Arquivos operacionais gerados em uso, como bancos SQLite, anexos, XMLs enviados, uploads e streams `.m3u8`, ficam ignorados pelo Git.
Schemas SQL necessarios para boot dos apps embarcados, como
`apps/automacao/source/schema.sql`, fazem parte do codigo e devem permanecer
versionados.

Os manifests podem separar atalhos em `dashboards`, `cadastros`, `workflow`, `compras`, `financeiro`, `relatorios` e `import_export`; configuracoes especificas entram em `config_groups`.

## Permissoes por usuario

Usuarios com `perfil='admin'` acessam todos os apps e funcoes.

Usuarios comuns dependem da tabela `usuario_app_permissoes`:

- `app_key`: app liberado, como `financeiro` ou `automacao`
- `recurso`: funcao do app, como `dashboard`, `contas`, `categorias`, `compras`, `pagar`, `receber`, `config`; use `*` para liberar o app inteiro
- `permitido`: `1` libera o recurso; em chaves `menu:...`, `0` bloqueia o item

Cada destino do menu aparece individualmente em **Config > Usuarios e acessos**.
Marcar libera e desmarcar bloqueia para usuarios comuns, inclusive quando ha
permissao geral para o modulo. A busca localiza itens por nome, modulo ou categoria.
Administradores mantem acesso integral. Veja o [mapa e as regras por item](docs/ACESSOS_POR_ITEM_MENU.md).

O menu principal e as abas internas do financeiro ocultam recursos sem permissao.
As rotas `/apps/<app_key>` tambem validam essa permissao no servidor, inclusive
quando o endereco e digitado diretamente. Webhooks, uploads e compartilhamentos
marcados como publicos pelas integracoes permanecem acessiveis sem sessao.

## Financeiro

O app financeiro fica em `apps/financeiro` e roda integrado ao shell do NanotechSoft. Os dados foram migrados do backup JSON inicial para MySQL nas tabelas `financeiro_registros` e `financeiro_config`.

O Dashboard Financeiro e as telas de Contas a Pagar e Contas a Receber possuem a ação **Imprimir PDF**. Os relatórios mantêm a conta, o período, o status e a busca atualmente selecionados. Em Contas a Pagar e Contas a Receber, os PDFs anexados aos títulos ou aos lançamentos vinculados são acrescentados ao final do relatório em um único arquivo, sem duplicar um mesmo anexo físico. O dashboard continua usando a caixa de impressão do navegador.

Na tela **Importar Extrato**, o histórico de importações permite trocar a conta de um lote inteiro ou excluir somente as transações bancárias daquela importação. A troca acompanha lançamentos, títulos e compras vinculados; a exclusão remove as conciliações, mas preserva os registros do sistema, deixando-os desvinculados para evitar perda acidental.

Na **Conciliação**, os matches confirmados são a fonte única do vínculo banco-lançamento. As criações em lote ignoram transações já vinculadas ou com candidato similar, e títulos não podem tomar uma transação pertencente a outro lançamento. Ao carregar estados gravados por versões anteriores, o app restaura vínculos parciais e cancela somente títulos/lançamentos comprovadamente duplicados que tenham sido gerados do próprio extrato.

O tema padrao do portal continua sendo `Rio Branco`. O tema original do financeiro fica disponivel como `Fin Blue`; nenhum deles e aplicado automaticamente ao abrir um app.

## Login, menus e acessos obrigatorios

- Somente Nanotech e Render apresentam o portal de aplicativos. Os demais
  deploys abrem a aplicacao contratada apos o login unico; Rio Branco abre RioB.
- A autenticacao e a sessao continuam centralizadas no NanotechSoft, inclusive
  quando a tela inicial e a aplicacao. Nao criar login paralelo nos modulos.
- Config > Usuarios e acessos e o cadastro central de pessoas e autorizacoes.
  Os menus e o catalogo de funcoes usam os mesmos recursos dos manifests.
- Sempre que criar, alterar, mover ou remover uma funcao/modulo/rota, atualizar
  a documentacao afetada e o catalogo de acesso dos usuarios no mesmo trabalho.
  Revisar `recurso` no manifest, verificacoes no servidor, menus e testes de
  usuario autorizado e nao autorizado. Ocultar menu nao substitui autorizacao.
- Atualizar o catalogo nao significa conceder acessos automaticamente: preservar
  as escolhas existentes; novas funcoes exigem liberacao em Config (ou acesso
  integral explicitamente concedido ao modulo).
- Nanotech e Render compartilham o codigo de navegacao. Espelhamento de dados
  continua uma operacao separada; Render permanece somente leitura ate existir
  definicao explicita de uma nova arquitetura de dados.

O cadastro usa `GET/POST /api/usuarios` e `PUT /api/usuarios/<id>`. O payload
`permissoes` mapeia modulo para lista de recursos, por exemplo
`{"riob": ["vendas", "estoque"]}`. Omitir o campo preserva os acessos.
As escolhas individuais usam `permissoes_menu`, com modulo, chave do menu e
valor booleano. Omitir esse campo preserva as escolhas; uma atualizacao parcial
altera somente as chaves enviadas. Recursos gerais permanecem separados.
O catalogo retornado por GET respeita o contrato do deploy. As portas auxiliares
8898/8899 do RioB ficam em loopback; usuarios entram pelo HTTPS principal,
que aplica a sessao e as autorizacoes antes de encaminhar ao RioB.

## Menu principal por modulo

O cabecalho mostra o titulo e, abaixo dele, o usuario conectado a esquerda;
o nome abre Minha conta. A ponta direita exibe a logo cadastrada, preservando
suas proporcoes. Sair permanece visivel a direita da logo, inclusive com o menu recolhido. `Config > Logo` permite pre-visualizar,
enviar (PNG/JPEG/WebP ate 2 MB) ou remover a imagem deste ambiente e configurar
a URL de destino do clique, aberta em nova aba. E possivel salvar somente a URL,
preservando a imagem. URLs aceitam HTTP/HTTPS; campo vazio usa
`https://renansc.github.io/`. Sem imagem, a barra sempre mostra `Nanotechsoft`
com link para esse site, mesmo que uma URL personalizada esteja salva.
O recurso `sistema:logo`, definido em `portal.app.json`, aparece em
`Config > Usuarios e acessos > Sistema`; administradores e usuarios com esse
recurso (ou `sistema:*`) podem alterar a logo e seu link. Nenhum acesso e concedido
automaticamente. `POST/DELETE /api/config/logo` validam sessao e permissao;
o Render bloqueia essas escritas. A imagem e validada e normalizada em PNG,
com ate 640x240 pixels, e persistida em `portal_config.logo_data` no banco do
ambiente; a URL fica em `portal_config.logo_url`. Remover a imagem preserva a
URL para uma futura logo. O startup local adiciona as colunas de forma
idempotente; caches antigos sem elas exibem o tema e o link Nanotechsoft padrao.

O cabecalho reune identificacao, menu e logo em uma unica linha.
Quando faltar largura, o botao de menu abre a navegacao lateral na mesma linha.
O icone de usuario abre `Config > Minha conta`, com os dados da sessao atual;
administradores podem abrir o proprio cadastro em Usuarios e acessos.
A selecao de temas fica somente em `Config > Temas`.

No RioB, o balao flutuante abre Comunicacao e a seta ao lado retorna ao topo
da pagina, inclusive dentro do frame integrado. O recurso permanece `chat`,
exibido no catalogo como `Comunicacao (chat)` pelo `recurso_nome` do manifest;
permissoes existentes e autorizacao das APIs continuam usando a mesma chave.
Minha conta e retorno ao topo nao concedem acesso adicional. Recuperacao de
senha permanece uma etapa futura.

O popup de Comunicacao tem tres botoes no topo: Chat, IA e Telefonia, com um
unico Minimizar. Chat concentra contatos, mensagens e anexos; IA agrupa a
Conversa IA e as ferramentas do Agent IA; Telefonia concentra contatos/ramais,
discagem externa, atendimento, encerramento e teclado de tons. Trocar a opcao
preserva rascunhos e chamadas ativas. O atalho Telefonia abre esse painel;
configuracao SIP continua em Config. Os atalhos `#comunicacao:chat`,
`#comunicacao:ia`, `#comunicacao:telefonia` e o legado `#agentia` abrem o mesmo
popup. Os manifests dos atalhos Chat/IA/Telefonia explicitam o recurso `*`,
preservando as liberacoes existentes. No proxy RioB, APIs de chat continuam
exigindo `chat`, SIP continua exigindo `config`, e Agent IA continua filtrando
dados e acoes conforme os acessos do usuario.

Cada aplicativo contratado e autorizado tem seu proprio item no menu principal.
As operacoes e os cadastros ficam dentro desse item, agrupados por funcao.
Dashboard, Config, Relatorios e Import/Export permanecem como menus comuns.
Cadastros e Workflow deixam de ser itens globais, sem mudar URLs ou recursos.
O agrupamento deriva dos mesmos manifests usados por Config > Usuarios e acessos;
reorganizar atalhos nao altera nem concede permissoes. Ao adicionar uma funcao,
classificar seu grupo e recurso no manifest e verificar o menu de usuario restrito.

## Menu do Rio Branco (setembro de 2026)

O cliente `rio-branco` usa o perfil dos manifests definido em [Menu conforme PDF](docs/MENU_RIO_BRANCO_PDF.md): DASHBOARD, WORKFLOW, GESTAO, CADASTRO, RELATORIOS, DADOS, ESTOQUE, MONITOR, CONFIGURAR e DOCUMENTOS, com os modulos identificados dentro de cada menu. Os demais clientes mantem a navegacao por modulo. Desde 20/10/2026, o Financeiro esta habilitado no Rio Branco; Ponto, Store, Cameras e ESXi permanecem desativados somente nesse cliente. Os recursos do Financeiro e das demais funcoes aparecem em Config > Usuarios e acessos, sem ampliar automaticamente as concessoes individuais.

## Auditoria dos atalhos do Rio Branco

Em 14/09/2026 a auditoria dos atalhos restaurou **DOCUMENTOS > Automacao >
Manuais das maquinas**, incluindo os guias e PDFs existentes, e moveu os manuais
de Chamados para DOCUMENTOS. Tambem recuperou os atalhos operacionais e de
configuracao omitidos pelo perfil anterior. A cobertura compara os destinos dos
manifests com o menu efetivo, alem das permissoes; veja a auditoria em
`docs/MENU_RIO_BRANCO_PDF.md`. Arquivos e concessoes existentes sao preservados.

## Finalizacao da contagem de estoque

ESTOQUE > Baixas por perda registra desperdicio, avaria, quebra, vencimento,
extravio e outros motivos, com justificativa e conferencia antes de descontar
do saldo. Historico conserva quantidade, responsavel e saldos anterior/posterior.
Usa o recurso proprio `riob:estoque_perdas` em Usuarios e acessos. Ver
[Baixas por perda](apps/riob/source/docs/BAIXAS_POR_PERDA.md).

ESTOQUE > Contagem possui Finalizar contagem: abre conferencia com saldo atual e,
apos confirmar, ajusta os produtos contados e grava o historico. Faltas entram
como desperdicio; sobras indicam possivel erro de contagem. RELATORIOS > Contagens,
desperdicio e sobras consulta os registros por periodo e permite imprimir PDF.
Em CONFIGURAR > Usuarios e acessos, liberar `estoque_contagem_finalizar` para
ajustar e `estoque_contagem_relatorio` para consultar; o recurso de leitura
`estoque_contagem` permanece. Manifests podem declarar `access_resources` para
acoes internas sem criar atalhos duplicados. Detalhes em
[Contagem de estoque](apps/riob/source/docs/CONTAGEM_ESTOQUE.md).


## Auditoria de navegacao e tarefas (14/09/2026)

A auditoria das telas, rotas e funcoes do Rio Branco esta em [Auditoria de navegacao](docs/AUDITORIA_NAVEGACAO_RIO_BRANCO.md), com inventario CSV, correcoes de atalhos, separacao de tarefas e verificacoes de acesso. Nenhuma permissao individual e concedida automaticamente.

## Identificacao e telas integradas (15/09/2026)

O titulo do cabecalho usa sempre o nome do contrato ativo do deploy, independente
da funcao e do tema: Rio Branco, Senhor Shopp ou o nome cadastrado no ambiente.
O icone de conta e o usuario conectado ficam a esquerda; a marca Nanotechsoft
(ou logo configurada) e Sair ficam a direita. Config e outros apps usam o mesmo
cabecalho. Sem perfil configurado, o titulo e NanotechSoft.

XML e Email mostram apenas a tarefa selecionada dentro do shell. Seus menus
legados sao removidos da pagina integrada; formularios, filtros e links internos
voltam pelo portal sem empilhar cabecalhos. CSVs, PDFs, APIs e previews de e-mail
preservam seus formatos. As URLs e os recursos XML `*`, Email `operacao` e
`backup` continuam no catalogo de Usuarios e acessos, sem conceder permissoes.
O antigo modo completo RioB redireciona para a aplicacao integrada. Documentacao
RioB possui atalho em Documentos com `riob:config`, validado no servidor tambem
para URLs diretas e arquivos; nao ha concessao automatica.

Configurar tambem seleciona uma unica tarefa: Minha conta, Temas, Logo, Usuarios
e acessos, Clientes e modulos ou Backup do portal. As tres ultimas continuam
exclusivas de administradores, com os mesmos bloqueios nas APIs. Conta e Temas
continuam comuns a usuarios autenticados; Logo continua usando `sistema:logo`.
Clientes e Backup possuem atalhos explicitos no menu administrativo.

## Telas por tarefa no portal (15/09/2026)

Os atalhos abrem somente a tarefa selecionada, com o cabecalho e o menu
principal do deploy. As entradas antigas `/original` redirecionam para a URL
integrada, preservando caminho, filtros e metodo HTTP. O manifest usa a entrada
integrada tambem em `standalone_url`. Nao existe segundo menu de aplicativo.

Tecnologia concentra Verificar agora/Testar velocidade na Visao geral, alertas
de e-mail em Configuracao e explicacoes de escopo em Agentes e protocolos.
Chamados exibe Novo chamado somente na fila; Agenda, Historico e Documentos
mostram suas proprias tarefas, inclusive antes do carregamento dos dados.
Automacao extrai o conteudo entre marcadores do template e aplica seus estilos
somente dentro da tarefa, preservando os botoes e a identidade do portal.

Os mesmos recursos continuam em Usuarios e acessos: Tecnologia usa dashboard,
equipamentos, historico, config e backup; Chamados usa dashboard, chamados,
agenda, historico e documentos; Automacao explicita o recurso existente `*`.
Nenhuma concessao e criada. Sessao, contrato e bloqueios do servidor continuam
valendo tambem nos aliases. Testes: `tests/test_module_tasks.py` e
`tests/check_module_tasks.py`, com dados sinteticos e sem escritas de negocio.

## Correcao de menus de Tecnologia (16/09/2026)

MONITOR > Tecnologia passa a oferecer Monitoramento de link e Monitoramento de
backups; CONFIGURAR > Tecnologia oferece Planos de backup e Instalar agentes de
backup. Historico carrega medicoes ao abrir diretamente pelo menu. Os recursos
existentes sao explicitados no catalogo de Usuarios e acessos e validados pelas
APIs, sem conceder acessos. A cobertura de Tecnologia, Automacao e Chamados
compara as telas originais com os menus dos perfis Rio Branco e Nanotech:
[Auditoria dos tres modulos](docs/AUDITORIA_TRES_MODULOS.md).

## Protocolo da impressora a laser Cyklop

DOCUMENTOS > Automacao > Manuais das maquinas inclui o PDF original **Laser
communication protocol N8 V1.2**. A Cyklop tambem integra o inventario de maquinas
monitoraveis do Rio Branco, com seis pontos de estado e contadores, aguardando
telemetria pelo gateway. A conexao TCP/RS232 ainda precisa ser implementada e
configurada. Documento, PDF e monitoramento reutilizam `automacao:*` em Config >
Usuarios e acessos, com validacao no servidor e sem conceder novas permissoes.
Detalhes em [Protocolo Cyklop](apps/automacao/source/docs/IMPRESSORA_LASER_CYKLOP.md).

**CADASTRO > Automacao > Manual-documentacao** permite enviar PDFs de ate 20 MB,
com titulo, equipamento, tipo e descricao. Eles ficam junto dos documentos
existentes em **DOCUMENTOS > Automacao > Manuais das maquinas**, preservados no
banco local. Em Usuarios e acessos, `automacao:documentos` libera consulta e
`automacao:documentos_cadastrar` libera cadastro; `automacao:*` preserva acesso
integral. O servidor verifica essas permissoes tambem nas URLs diretas e nos
arquivos; nenhuma permissao individual e concedida automaticamente.

## Custo do produto

GESTAO > RioB > Custo do produto cadastra formulas por produto agua/PET/retornavel,
com PET/garrafa, tampa, rotulo e demais itens informados por uma unidade pronta,
preco automatico da ultima compra fiscal por NF-e ou SPED, ou valor
provisorio enquanto nao existe referencia valida, agua quente em litros e R$/L, e estimativa
por litro e por garrafa.
Reutiliza o cadastro de estoque e exige `riob:custo_produto` em Config > Usuarios
e acessos, sem conceder permissoes automaticamente. Veja
[Custo do produto](apps/riob/source/docs/CUSTO_PRODUTO.md).

Custo do produto tambem oferece uma receita de **xarope base** e compostos por
sabor, com rendimento e custo por litro. Cada composto informa quanto de base
entra no lote e quantos litros de bebida pronta o lote produz. O custo por 1000
litros e derivado automaticamente por `custo do lote * 1000 / rendimento`; as
apresentacoes PET/retornavel herdam esse custo. Agua nao exige xarope.
Alterar a base recalcula as estimativas. O recurso continua `riob:custo_produto`,
identificado como Custo do produto: formulas, vinculo explicito pela descricao
SPED do cadastro de produto, autocomplete de apresentacoes PET por sabor, embalagens por unidade, conversoes
XML, pacotes, valores provisorios, rateios, caldeira por hora e combustivel por
44 h semanais em Usuarios e acessos.
Quando uma apresentacao PET de um sabor ja possui formula, as apresentacoes
faltantes de 200 ml, 600 ml e 2 L podem ser preenchidas para revisao com o mesmo
xarope composto, a tampa existente e preforma/rotulo unicos do volume correto.
O rateio de combustivel tambem pode usar automaticamente todos os
abastecimentos concluidos do mes mais recente com lancamentos. O total e
dividido pelo volume mensal de producao e o card identifica periodo, registros,
litros abastecidos e custo por litro produzido.

DASHBOARD > RioB > Custo do produto mostra somente o custo atual dos itens com
formula de producao. Cards apresentam xarope base, compostos, rateios e os
grupos Agua, PET e Retornavel por sabor, separando custo sem e com rateio por
unidade/pacote e detalhando PET/garrafa, tampa e rotulo por garrafa, pacote e
1.000 L. Para 2 L, a tela explicita 500 garrafas/1.000 L. Os compostos mostram
separadamente os ingredientes do sabor e o sabor com a base por litro de bebida
pronta; a base pura continua em R$/L de xarope. Nao ha serie
diaria ou historica. O recurso de consulta
`riob:custo_produto_dashboard` e independente do cadastro. Precos vem das NF-e de
fornecedores importadas ou dos resumos C170 sincronizados pelo SPED; em empate de
data, a NF-e confirmada tem prioridade. Embalagens sem conversao conhecida exigem capacidade.
Descricoes SPED fortemente compativeis e nao ambiguas podem completar o preco de
um ingrediente antigo cadastrado manualmente. A metodologia preferencial para
itens sem vinculo XML e preencher **Descricao exata no SPED** em Cadastros >
Produtos; o valor do 0200/C170 e ligado ao produto por igualdade normalizada e
nao pode ser repetido em outro cadastro ativo. Por exemplo,
`CONCENTRADO P/REFRI FRAMBOESA BD25 C/C` pode ser amarrado a
`Concentrado liquido para ref. framboesa`. Um nome tecnico unico como DIATOMITA
continua reconhecendo a descricao fiscal mais longa apenas como compatibilidade
para produtos ainda nao revisados.
Unidades internas sao resolvidas pelo 0190; quando o C170 informa saco sem a
capacidade, o custo solicita o fracionamento real em kg por saco.
Rotulos truncados e preformas tambem podem ser ligados por assinaturas unicas de
sabor/dimensao ou cor/faixa de peso; qualquer duplicidade permanece pendente.
Sem compra/conversao nem valor provisorio, a estimativa fica pendente. Nenhum
acesso e concedido automaticamente.

RELATORIOS > RioB > Custo produto abre a memoria dos mesmos valores do
dashboard. O PDF separa uma folha por sabor e demonstra a formacao do xarope
base, os ingredientes do composto, as apresentacoes e os rateios. Cada item
identifica a fonte XML/NF-e, SPED ou provisoria, numero e data da nota, unidade e
valor de compra, conversao aplicada e custo usado na formula, alem do fechamento
por 1.000 L, litro, unidade e pacote. Possui filtros de linha/produto e impressao
ou salvamento em PDF pelo navegador. Reutiliza a permissao somente leitura
`riob:custo_produto_dashboard`; nao libera edicao de formulas.

Custo do produto reaproveita os vinculos confirmados entre XML e estoque para
resolver ingredientes renomeados e consultar o ultimo valor sem exigir pedido
em Compras. Codigo/fornecedor ou codigo/descricao historica devem identificar
um unico produto. Acucar em venda a ordem entra na referencia; TO/tonelada
converte para kg e capacidade de saco ja cadastrada e reutilizada quando a
apresentacao confirmada corresponde. O catalogo identifica o recurso existente
`custo_produto` como Custo do produto: formulas, pacotes, valores provisorios,
rateios, caldeira por hora e combustivel dos abastecimentos; dashboard conserva
`custo_produto_dashboard`. APIs e bloqueios individuais mantem a autorizacao,
sem novas concessoes. Detalhes e limites no documento CUSTO_PRODUTO.md do RioB.

Em 23/09/2026, GESTAO > Custos diarios por grupo (`#custoDiario`, recurso
`custo_diario`) passa a informar producao real, pessoal e despesas por grupo.
Dashboard de custo do produto mantem o recurso `custo_produto_dashboard` e
oferece somente o custo padrao atual por garrafa e pacote.
Gastos compartilhados sao rateados pelos litros. Desperdicio vem exclusivamente
das faltas em contagens finalizadas, agrupadas por setor/grupo de estoque;
perdas especificas de producao ficam para uma etapa futura. As APIs
`/api/custo-diario` (GET/PUT) e `/api/custo-diario/dashboard` (GET) validam sessao,
recursos e bloqueios individuais; nao concedem acesso nem movimentam estoque.
Regras, snapshots e limites em `apps/riob/source/docs/CUSTO_DIARIO.md` na raiz.

**DADOS > RioB > Totais de PDVs por vendedor** importa o PDF de Cobertura
Vendedor/Superv., com conferencia antes de substituir a carteira de cada vendedor.
Grupos de embalagem passa a calcular o percentual sobre esse total: 8 de 400
PDVs = 2%, independentemente de quantos compraram no periodo. Novas importacoes
atualizam a base dos calculos; sem carteira, percentual pendente.
Liberacao em Usuarios e acessos: `riob:vendas_pdvs`. Ver
[Totais de PDVs](apps/riob/source/docs/PDVS_POR_VENDEDOR.md).

## Preço médio e variação (07/10/2026)

Relatorios > RioB > Vendas > **preço med.varia** mostra cidade, produto,
minimo, maximo e PDVs. No PC, RioB/CLT/Autonomos ficam ao lado do submenu;
datas, Atualizar, Limpar filtros, Vendedor e Grupo ficam na linha seguinte.
Nao repete periodo, vendedor ou grupo na tabela nem exibe seletor de mes.
O clique abre os PDVs da linha em popup, com preco medio ponderado e ordenacao
por nome ou valor. Sem datas, preenche o ultimo mes disponivel; um limite
informado preserva o intervalo aberto. Limpar filtros restaura o periodo inicial.

Config > Usuarios e acessos conserva as escolhas individuais de variacao e
preco medio sob `riob:vendas`, sem conceder acessos. Os links antigos abrem a
mesma aba. APIs antigas, dashboard e PDF permanecem compativeis. Ver
[Precos por cidade e ordenacao](apps/riob/source/docs/ORDENACAO_PRECOS.md).

## Vendas anual: ranking (08/10/2026)

Vendas Anual posiciona RioB/CLT/Autonomos junto ao submenu e datas, acoes,
vendedor e cliente em uma linha no PC. Limpar filtros tambem limpa o periodo.
O ranking ordena da maior perda em hectolitros para a menor ou vice-versa:
lista vendedores quando Todos esta selecionado e clientes ao escolher um
vendedor. O seletor Cliente acompanha essa relacao. Clicar abre as vendas em
popup paginado, com os mesmos filtros. Preserva formulas e acessos individuais;
veja [regras e validacao](apps/riob/source/docs/VENDAS_ANUAL_RANKING.md).

## Importacao de notas de manutencao (09/10/2026)

Gestao de Frota > Manutencoes importa TXT/CSV gerado a partir de notas manuais
e ODS no padrao LOCAL/TIPO-AGRUPADO/VEICULO/DIA/MES/DESC/VALOR/ID,
com previa obrigatoria de documento, fornecedor, veiculo, itens, valores e
alertas. O leitor aceita `|`, ponto e virgula ou tabulacao, com ou sem cabecalho,
preserva campos incertos e linhas repetidas e evita duplicidade na reimportacao.
As notas entram na fila de conferencia antes do cadastro definitivo. O acesso
continua no item Manutencoes (`frota`), sem novas concessoes. Consulte
[formatos, API e validacao](apps/riob/source/docs/IMPORTACAO_TXT_MANUTENCAO.md).

## Relatorio mensal de frota (21/10/2026)

Relatorios > Frota apresenta abastecimentos por mes e veiculo, com litros,
valor, preco medio, quilometragem apurada e media ponderada de KM/L. O primeiro
abastecimento do periodo usa o ultimo registro anterior como base. ARLA integra
os custos e litros, mas fica fora da media de rendimento. A mesma tela abre o
PDF do periodo. O acesso continua no recurso `riob:frota` e no item individual
de relatorios de frota, sem novas concessoes. Detalhes em
[API e dados do RioB](apps/riob/source/docs/API_E_DADOS.md#get-apifrota_relatoriomensal).

O dashboard de frota tambem exibe, por veiculo, os KM totais rodados apurados
em todo o historico e a media geral ponderada. Em Relatorios > Frota, Consumo e
rodagem permite filtrar um periodo inclusivo e um veiculo, consultar KM total,
litros totais de combustivel usados, litros com intervalo valido e media geral,
alem de abrir o mesmo resultado em PDF. ARLA permanece fora dessa apuracao de
rodagem e rendimento. O recurso continua `riob:frota`, sem novas concessoes.

## Posicao de estoque do dia por grupo (22/10/2026)

Relatorios > Posicao de estoque do dia permite escolher uma data e um grupo
para consultar saldo inicial, entradas, saidas e saldo final de cada produto,
com totais por grupo e PDF. Produtos mostram pacotes/caixas e o total em
unidades-base; o agrupamento usa o cadastro exato para não misturar bebida,
rótulo e insumo com nomes parecidos. A fotografia usa todos os movimentos registrados
ate o fim do dia selecionado. O acesso permanece no recurso `riob:estoque`, com
controle individual do item de relatorio e sem novas concessoes. Detalhes em
[Posicao de estoque do dia](apps/riob/source/docs/RELATORIO_POSICAO_ESTOQUE_DIA.md).
