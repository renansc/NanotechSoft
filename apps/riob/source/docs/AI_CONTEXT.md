# AI Context for RioBranco

This file is a compact context pack for agents and maintainers.

## What this repository is

RioBranco is a monolithic internal web app with:

- a single Flask backend in `server.py`
- a single-page frontend in `RioBranco.html`, `script.js`, and `style.css`
- MariaDB as the primary database
- Docker Compose and Nginx for runtime and proxying
- operational modules for fretes, estoque, NF-e, frota, vendas, chat, SIP, cameras, backups, ESXi monitoring, and industrial automation monitoring

## Read order

If you need context fast, read these files first:

1. `docs/README.md`
2. `docs/ARQUITETURA_SISTEMA.md`
3. `docs/DIAGRAMAS_E_PROCESSOS.md`
4. `docs/OPERACAO_E_DEPLOY.md`
5. `docs/NFE_RECEITA_E_INTEGRACAO.md`
6. `docs/API_E_DADOS.md`
7. `docs/ROTAS_E_RECURSOS_COMPLEMENTARES.md`
8. `docs/PLANO_REFATORACAO_E_PENDENCIAS.md`

## Main files

- `server.py`
  - backend routes, schema bootstrap, business rules, PDF generation, integrations, and operational helpers
- `script.js`
  - frontend logic, menus, requests, modals, dashboards, and UI flows
- `style.css`
  - global styles for the app UI
- `RioBranco.html`
  - the main frontend shell
- `dashboards.html`
  - TV or kiosk view for operational dashboards
- `tools/riob_agent.py`
  - command-line operational helper for backup, deploy, status, and Git
- `tools/riob_agent_web.py`
  - browser-based wrapper for the operational helper
- `tools/riob_context.py`
  - repo-aware brief generator used to analyze a request before editing
- `/srv/sensoresMonitor/monitoramento-industrial-v5.0`
  - external Flask app mounted read-only by Compose and exposed at `/monitor/automacao/`

## Useful commands

- `../../../up.sh`
  - rebuild and start the integrated portal and RioB stack without replacing data
- `../../../down.sh`
  - stop portal and RioB applications while preserving databases
- `../../../update.sh`
  - pull the current branch and redeploy applications without operating databases
- `../../../git-safe-push.sh -m "message"`
  - validate, commit, and push through the repository-safe workflow
- `python3 -m unittest discover -s tests -v`
  - run the Python test suite
- `python3 -m compileall server.py tools tests`
  - quick syntax check for Python files
- `pip check`
  - verify installed Python dependencies
- `./riob-agent brief "corrigir o fluxo da NF-e"`
  - generate a compact brief with likely files, workflow, and validation steps
- `./riob-agent validate`
  - run the quick baseline checks: compileall, unittest, and pip check

## Assistant rules of thumb

- Do not guess APIs, routes, or table names when the repository can confirm them.
- Prefer the smallest useful patch over broad refactors.
- Preserve the current style in the large legacy files.
- In fretes created or linked from an outgoing XML, keep the trip summary
  synchronized when the truck is attached later: inherit `veiculos.km_atual`
  when the frete has no KM, inherit `cargas.peso_total` and the load delivery
  count when the corresponding frete fields are empty, count each linked
  outgoing NF-e as at least one delivery, and propagate the truck/context to
  the XML links without overwriting larger totals entered manually.
- Outgoing NF-e cards in the Kanban must be consolidated instead of duplicated:
  reuse an active card for the same destination city; when an archived frete
  contains multiple cities, register or extend that group in `cargas_rotas`;
  later XMLs whose cities belong to that route must reuse one active route card
  even before a truck is linked. Never merge active cards assigned to different
  trucks.
- Manual freight-card union in the main RioB Kanban depends only on both active
  cards having the same assigned truck. Dates, statuses, routes, cities, loads,
  drivers, and helpers may differ; the destination status wins. Transfer all
  operational links transactionally and retain the archived source history.
  Each union must persist its before snapshots and exact transferred record IDs;
  undo unions in reverse order, restoring both cards and their operational links
  transactionally while retaining union and undo audit entries.
- Daily-sales evidence can arrive as TXT, load PDF, and outgoing NF-e XML. TXT
  keeps its seller from the source; PDF must not be imported without an operator
  selecting the responsible seller. A deterministic TXT/PDF pair may be joined
  automatically only when the active SELLOUT confirms the same date, seller,
  city, one final map, and the PDF/final map suffix; write an audit entry and
  preserve both originals. Ambiguous unions, separation, and movement between
  cards require explicit confirmation. Never merge cards assigned to different
  trucks or dates. The outgoing-XML/freight link remains the definitive RioB
  Kanban link after the sales card reaches Loading.
- Daily-sales validation has three evidence stages: TXT received, load PDF
  formed, and final SELLOUT confirmed. Import SELLOUT as CSV/XLSX and preserve
  its customer, route, map, address, city, driver, and helper fields. Match by
  map first; before a PDF exists, use order date plus seller. SELLOUT is the
  final operational confirmation, but differences in gross value or customer
  count must stay visible instead of rewriting the prior TXT/PDF evidence.
- The recurring three-file routine is exposed under `Import -> Importar
  SELLOUT`. Resolved city, route, and map values must appear on the final card.
  Suggest a registered truck from the map prefix, but never fabricate a driver
  or helper when the SELLOUT field is blank/`000-`.
- The Daily Sales workflow weekly-load report uses the HTML ISO-week label but
  its operational interval runs from Sunday through Saturday (for example,
  `2026-W33` is 2026-08-09 through 2026-08-15). It lists one row per PDF load,
  including cards already sent to freight. Prefer current
  card/freight assignments and fill missing truck, crew, city, and route from
  the active SELLOUT; never invent missing crew names.
- The customer CSV/XLSX and route-table PDF are reference imports for this
  reconciliation. They enrich missing address/city/route descriptions and do
  not replace the original uploaded documents.
- PDF signature deduplication must not silently swallow a reimport. If the prior
  PDF card is logically deleted and has no freight, reimport reactivates that
  same card, updates its synthetic order and card to the operator-selected
  seller in one transaction, and records the previous/new seller in history.
  An active duplicate returns a visible conflict identifying its card/seller;
  a PDF already linked to freight can never be reassigned by reimport.
- Sending a Daily Sales card to freight follows the same crew rule as the main
  RioB freight form: when no separate delivery person/support is selected, a
  driver marked both `is_motorista` and `is_entregador` is assigned to both
  roles and may go alone. Validation errors must name only the fields actually
  missing instead of presenting a generic city/truck/crew warning.
- A Daily Sales card creates its RioB freight in `liberado`, as a future-load
  plan, never directly in `carregando`. Do not block this transition because
  the selected truck or crew is still assigned to an active trip: their
  availability must be enforced only when the planned freight advances to the
  effective loading stage.
- The fleet reports task includes a monthly on-screen fuel report filtered by
  month and vehicle. Its KM/L is weighted by valid travelled kilometres and
  the litres from the corresponding completed fuel entries. Use the last valid
  propulsion-fuel entry before the selected month as the first baseline. ARLA
  remains in volume and cost totals but never advances the odometer or enters
  KM/L. Keep the existing `frota` resource and `gestaofrota:relatorios`
  individual menu permission.
- The same fleet reports task includes a consumption-and-distance report with
  inclusive start/end dates, optional vehicle, and PDF. It includes only
  Diesel S500, Diesel S10, and ARLA vehicles, separates those three volumes,
  and shows their general totals in the screen and PDF header. ARLA is included
  in total volume but excluded from distance and weighted overall KM/L. The fleet
  dashboard uses the whole history to show that total distance beside the same
  weighted overall average. Reuse `frota` and the existing individual report
  permission; do not grant access automatically.
- In freight `Ver dados/Carga`, a linked Daily Sales PDF remains the primary
  operational source even after outgoing XMLs are attached. Preserve PDF map,
  route, cities, seller, weight, deliveries, volumes, total, bonus, and product
  quantities. XML may fill only missing fields/items. De-duplicate products by
  normalized product code (or normalized name when code is absent), never add
  PDF and XML quantities for the same product, and label each displayed item's
  source. Stock movement still requires its separate confirmation workflow.
- In the daily TXT dashboard, `TOTAL DO PEDIDO` is the gross value. Items whose
  sales table is `91 - BONIFICACAO` compose the monetary bonus as
  `quantidade * valor_unitario`; daily and seller net value is always gross
  minus that bonus. Keep gross, bonus, and net visible together and calculate
  the bonus in a per-order aggregate so joining multiple items never repeats
  the order gross value.
- Daily TXT volume follows the report's physical-package total, including
  bonus packages. Quantities expressed in dozens must be converted for
  returnable packaging: GFA 600 ml uses two dozens per volume, GFA 200 ml CX48
  (`48/4`) uses four, and GFA 200 ml CX24 (`24/2`) uses two. Keep bonus volume
  visible as a subset of total volume, and calculate the monetary bonus
  percentage as bonus value divided by gross sales value.
- Daily-sales lists and dashboards expose a customer filter without changing
  the imported source. The annual sales report and dashboard compare year to
  date volume in hectoliters against the same months of the previous year,
  showing absolute and percentage increase/decrease and allowing seller and
  customer filters. Months after the latest imported month must not be counted
  as decreases.
- Daily-sales dashboards are live projections of active card sources. A logical
  card deletion must exclude its import/seller source (and every attached source
  of a composed card) from daily summaries and detail immediately, while keeping
  the original document and audit history. Any future financial edit must update
  the canonical order/item rows and the audit log in the same transaction; never
  maintain a separate cached total that can diverge from card state.
- Sales quotes under `Vendas > Orcamento` must reuse `estoque_produtos` as the
  canonical product master. Editable prices and percentages belong under
  `Config > Vendas`. Recalculate every issued quote on the backend and snapshot
  its product names, categories, prices, parameters, seller identity, and totals
  so later configuration changes never rewrite historical PDFs. Seller identity
  comes only from the portal `X-Usuario-*` headers; never add RioB-local login.
- TXT Daily Sales persistence contains only effective sales: `status=positiva`
  and `valor_total > 0`. Parse the full source file for structural validation,
  but never insert negative/zero visits in `vendas_diario_pedidos`, never retain
  their items, and never create their Kanban cards. The daily dashboard is a
  sales dashboard, not a visit/negativation archive.
- Keep every operational screen task-focused and clean. The main menu defines
  domains and its submenus define tasks; render only the selected task. Never
  leave configuration, reports, registrations, imports, and manual operations
  stacked together merely because they share a backend module. Configuration
  belongs under Config, reports under Relatorios, registrations under Cadastros,
  purchase-document intake under Compras, and stock position/movement/product
  maintenance/traceability under Estoque.
- Stock remains canonical in individual units. Stock screens display two lines:
  `pallets and packages/boxes` on top, without appending remainder units, and
  the exact canonical `Total: N uni` below. Keep each line unbroken and use
  `cx` instead of `caixas` in this compact display. Capacities are: water 150x12,
  PET 600 ml 132x12, GFA 600 ml 35x24, PET 2 L 80x6, PET 200 ml 304x12,
  GFA 200 ml CX48 48x48, and GFA 200 ml CX24 60x24. Never guess the GFA
  200 ml box variant when the product registration/name does not distinguish
  CX24 from CX48; in that case retain the canonical unit display.
- The stock dashboard has exactly two production blocks: `Retornavel` (`GFA`)
  and `PET + Agua` (`PET`, `AGUA`). Each active product appears once with
  current-week sales, current stock, weekly consumption forecast, and weekly
  production suggestion. The forecast converts the greater historical monthly
  reference (same month last year versus the average of up to three complete
  prior months) to seven days; the production suggestion deducts consumption
  already observed in the week and available stock. If no historical reference
  exists, the current-week pace is the documented fallback.
- Pending-load stock commitments are not a dashboard panel. They belong to
  `Relatorios > Estoque comprometido`, with inclusive load-date, stock-group,
  and product filters. The JSON and PDF must apply the same filters; the PDF is
  opened in the browser so it can be printed. This report must read both legacy
  `cargas` and current PDF-rooted `vendas_diario_kanban` groups. Unsent cards in
  import/review states remain committed; sent cards remain committed only while
  their freight status is `chegada`, `descarregado`, `liberado`, `carregando`,
  or `carregado`.
- A composed daily-sales card must never add TXT, PDF, and XML quantities as if
  they were independent stock issues. They are alternate evidence for the same
  load. For stock-decrement suggestion prefer official outgoing XML when linked,
  otherwise detailed TXT, and use PDF only as contingency. Keep quantities by
  source visible for reconciliation; actual stock movement still requires the
  existing confirmation workflow.
- A persisted outgoing NF-e/frete link is the source of truth for Kanban
  visibility: linked notes must remain searchable and visible after reopening
  the card, including notes also marked for maintenance and legacy records whose
  `nota_key` differs from the normalized access key. Filters must resolve the
  link by `nota_key`, access key, or note number. A linked note may be moved only
  to another active, non-archived frete, keeping a single definitive link and
  recording the transfer in both fretes' history.
- The pending-XML Kanban list must stay fast as history grows. Its default
  priority is: links in the current card, then unlinked notes, then links in
  other active fretes. Do not reopen/parse every XML file while listing.
  Links belonging to archived fretes are hidden by default and loaded only by
  explicit search or the interface option that includes archived history.
- When local runtime evidence is required, the project operator has authorized
  SSH access to localhost for read-only log and service inspection. Never store
  passwords or other credentials in this repository or in documentation.
- The Windows import server may be offline at any time and must never block
  `up.sh`, `update.sh`, or Git validation. Missing official paths below
  `/media/serverwin` produce an operational warning only. The root Compose
  mounts the `/media` parent read-only with `rslave`, so the existing automount
  becomes visible inside RioB when Windows returns. Never replace it with a
  writable local import directory; custom paths outside `/media/serverwin`
  remain mandatory and still block deployment when missing.
- A change is not complete merely because it works in the local Docker
  environment. For every RioB change that can reach production, explicitly
  validate both environments: confirm the intended commit is on `origin/main`,
  validate the local RioB deployment for the affected client, and separately
  confirm that the Render portal is running the intended portal revision. The
  Render service is read-only and does not proxy RioB or access the local
  Tailscale. Use `/healthz/cache` only to validate cache freshness; `/healthz`
  alone proves only that the portal process is alive.
- Code deployment and data deployment are separate operations. Never assume
  that a Git push or Render auto-deploy copies the local MySQL data. RioB uses
  the client's local `riobranco` schema; the Render portal reads only the
  client's isolated AlwaysData cache with a `SELECT` credential. Before
  attributing empty screens to frontend code, compare the local source count to
  the separately recorded cache snapshot.
  Never restore, synchronize, replace, or seed production data as part of a
  normal code deploy; require an explicit, backed-up, separately approved data
  operation.
- The integrated portal and RioB must use the same MySQL server and credentials,
  configured by `NS_DB_HOST`, `NS_DB_PORT`, `NS_DB_USER`, and
  `NS_DB_PASSWORD`. `NS_DB_NAME` selects the portal schema (`notechsoft`) and
  `RIOB_DB_NAME` selects the RioB schema (`riobranco`) on that same server.
  This rule applies to the local RioB profile only. The Render profile must not
  start RioB, configure `RIOB_BASE_URL`, or reuse local credentials; its
  `NS_DB_*` values point to the read-only AlwaysData cache.
- Removing an outgoing NF-e from a frete means "leave it available without a
  link", not cancel, discard, hide, or automatically recreate its card. Persist
  this as the manual `desvinculado` state, show it in the `sem_vinculo` filter
  immediately (including legacy `cancelado` rows whose origin is
  `desvinculado_kanban`), and only link it again after an explicit user action.
- Stock status uses a canonical beverage taxonomy and must merge duplicate
  product registrations by normalized flavor, volume, and presentation. Known
  flavors/families are grape, cola, orange, lemon/soda, raspberry, pineapple,
  Astuba, Laranjinha, citrus, tubaina, guarana, recyclable, 200 ml, 600 ml,
  2 L, returnable 600 ml and 200 ml, plus still and sparkling water. Default
  packs contain 12 units; PET 2 L packs contain 6; returnable 600 ml crates
  contain 24; returnable 200 ml crates contain 48; water packs contain 12.
  Explicit product codes or spelling variations must not create duplicate rows
  in the stock-status display when this canonical identity is the same.
- Finished production products in the `PET` and `AGUA` groups map source-specific
  codes to one stock product through `estoque_produto_codigos`. Keep NF-e input,
  SELLOUT/sales, outgoing NF-e, and manual codes as typed aliases; never assume
  that equal numeric codes from different sources mean the same product. Use
  beverage taxonomy only as the fallback, and never merge still and sparkling
  water.
- A physical opening inventory is an absolute balance, not an additive input.
  Submit it as `quantidade_atual` to the product adjustment endpoint, which
  records the auditable delta against the canonical consolidated balance.
- `Cadastros > Produtos de estoque` opens as a searchable product list. Keep its
  registration form collapsed until the operator selects `Novo Produto` or
  `Editar`; both actions expand the same form, while cancel/save returns to the
  list. Product search must cover name, canonical base, primary/source codes,
  packaging, and stock group, with an additional group filter. Do not split the
  existing combined product-registration and optional stock-adjustment flow.
  `Cadastros > Grupos de estoque` is a separate task. Operational stock screens
  keep top shortcuts to both registrations; the legacy `#estoque:cadastrar`
  route redirects to the product registration.
- The stock dashboard has one primary row per canonical active product. It shows
  current-month sales, the same month in the previous year, the average of up to
  three prior complete months, physical stock, committed stock, available stock,
  remaining monthly demand, and production suggestion. For finished GFA, PET,
  and water products, monthly reference demand is the larger available value
  between the prior-year month and recent-month average; subtract current-month
  sales and then available stock. Select exactly one sales import per reference
  month so overlapping caches never duplicate volume. A separate printable
  committed-stock report lists only products reserved by pending loads.
- Stock has two top-level operational areas: `PRODUCAO` and
  `ALMOXARIFADO_GERAL`. Production is split into `PRODUTOS` and
  `MATERIA_PRIMA`. Formula inputs (for example sugar, concentrate, flavoring,
  acidulant, preservative, coloring and carbon dioxide) belong to raw material;
  other non-commercial supplies belong to general warehouse. Dashboard groups
  are active records in `estoque_grupos`; the defaults displayed are returnable
  drinks, PET, water, caps, and preforms, while `OUTROS` starts hidden. Only
  active, registered products from groups marked `exibir_dashboard` may appear.
  Product deletion is logical: hide the registration and its aliases immediately
  but preserve every stock movement for audit. The stock dashboard refreshes its
  uncached stock projection every five seconds; historical monthly sales may be
  held in a short in-memory cache because imported sales sources are immutable
  and a newly activated import changes the cache key.
- Internal process management is task-oriented: `Processos` contains only the
  operational Kanban; `Dashboard > Processos internos` contains indicators;
  `Relatorios > Processos internos` contains filters and printable PDF; and
  `Cadastros > Tipos de processos` owns classification, color, and default SLA.
  Process status changes must be auditable in `processos_historico`; deletion is
  logical and preserves the record history.
- Purchase management uses `Workflow > Compras` for the request,
  quotation, approval, order, delivery, and receipt flow. `Compras > Previsao
  de compras` reuses canonical stock products and groups. Its forecast uses the
  greater consumption reference between the same month in the prior year and
  the average of up to three complete recent months; when neither exists it
  uses current-week pace. The purchase suggestion covers consumption during
  supplier lead time plus safety stock, then deducts current stock and open
  purchases and applies minimum lot and purchase multiple. Finished GFA, PET,
  and water products remain production suggestions, not purchase suggestions.
  Receipt closes the purchase workflow but never creates an automatic stock
  movement; XML/manual stock confirmation remains the source of truth.
- Each stock product may define a positive `estoque_minimo`; zero disables the
  rule. Saving the threshold or committing a stock movement at or below it
  opens one auditable `compras_solicitacoes` card with
  `origem=estoque_minimo`. Never create a duplicate while that product has an
  active purchase. Replenishment respects the product purchase minimum lot and
  multiple. Finished `PRODUCAO/PRODUTOS` remain production suggestions and do
  not generate automatic purchases.
- `Cadastros > Fornecedores e compras` reuses
  `gestor_email_fornecedores` and stores only purchase-specific supplier and
  product parameters in `compras_fornecedor_config` and
  `compras_produto_config`. Do not create a second supplier or product master.
  The purchase popup exposes an editable `Contato` panel for the selected
  supplier with representative, telephone, email, and address. Saving there
  updates only contact data and must not overwrite purchasing parameters. The
  same fields remain available in the supplier registration screen.
- When changing behavior, inspect tests and add or adjust them when practical.
- During dead-code sweeps, a missing direct reference is not enough to remove
  Flask routes, HTML callbacks, protocol handlers, library overrides or public
  integration entry points. Record newly discovered active resources in
  `docs/ROTAS_E_RECURSOS_COMPLEMENTARES.md`.
- Agent IA data answers must use cataloged `GET` routes, explicit allowed fields,
  the current Portal resource permissions, and bounded record samples. Never
  expose arbitrary SQL, credentials, secrets, or full unfiltered payloads to the
  language model.
- If you need to plan a change, generate a brief first instead of guessing the files.
- Prefer `./riob-agent brief "..."` when you need a concise, file-aware analysis before editing.
- If a flow touches deploy, backup, or integrations, mention the operational impact explicitly.
- Treat `docs/AI_RESEARCH_MANUAL.md` at the repository root as the permanent
  operational source of truth.
- If the context is incomplete, say what is missing instead of inventing details.

## High-signal areas

- NF-e and Receita logic is described in `docs/NFE_RECEITA_E_INTEGRACAO.md`
- API payloads and data rules are in `docs/API_E_DADOS.md`
- Deploy and recovery procedures are in `docs/OPERACAO_E_DEPLOY.md`
- Known technical debt and refactor priorities are in `docs/PLANO_REFATORACAO_E_PENDENCIAS.md`

## Local convention

- Keep filenames, routes, and status names consistent with the existing project vocabulary.
- Use ASCII-only edits unless the file already uses accented text.
- Favor explicit references to files and line-level behavior in explanations.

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

## Menu principal por modulo

O shell do portal mantem identificacao, menu e Sair na mesma linha, com menu
recolhido quando faltar largura. Temas ficam em Config e o icone de usuario
abre Config > Minha conta, usando a sessao unica.
O botao flutuante de Comunicacao usa um balao com contador de nao lidas e
mantem `toggleChatPopup` e o recurso `chat` (catalogo: Comunicacao (chat)).
A seta adjacente executa `voltarAoTopo` no documento do RioB, inclusive dentro
do iframe, respeitando a preferencia de movimento reduzido. A barra auxiliar
do Kanban reserva espaco para os dois botoes; o modo TV oculta ambos.

O popup tem Chat, IA e Telefonia no topo e um unico Minimizar. Somente a opcao
selecionada exibe seus controles. IA agrupa Conversa IA (historico I.A-Rio) e
Agent IA (ferramentas, voz e historico proprios), ambos dentro do popup.
`setCommunicationTab` preserva os rascunhos entre Chat e Conversa IA; telefonia
usa `phoneContactId`, separado do destinatario do chat. Trocar aba ou minimizar
nao encerra chamadas, nao limpa a discagem e nao marca conversas ocultas como
lidas. Uma chamada recebida abre Telefonia e a chamada ativa e indicada na aba.
`#agentia` e `abrirAgentIaDoChat` abrem IA > Agent IA; a ponte do portal tambem
aceita `#comunicacao:chat`, `#comunicacao:ia` e `#comunicacao:telefonia`.
Os recursos continuam os existentes: chat exige `chat`, SIP exige `config`
no proxy e Agent aplica o filtro de dados/acoes do usuario. Os manifests dos
aliases explicitam `*`; reorganizar as telas nao concede permissoes novas.

Cada aplicativo contratado e autorizado tem seu proprio item no menu principal.
As operacoes e os cadastros ficam dentro desse item, agrupados por funcao.
Dashboard, Config, Relatorios e Import/Export permanecem como menus comuns.
Cadastros e Workflow deixam de ser itens globais, sem mudar URLs ou recursos.
O agrupamento deriva dos mesmos manifests usados por Config > Usuarios e acessos;
reorganizar atalhos nao altera nem concede permissoes. Ao adicionar uma funcao,
classificar seu grupo e recurso no manifest e verificar o menu de usuario restrito.

## Navegacao conforme PDF (10/09/2026)

O perfil Rio Branco e documentado em `docs/MENU_RIO_BRANCO_PDF.md` na raiz. `#estoque:contagem` abre a conferencia separada do Acerto, com rascunho em memoria e exportacao CSV. Desde 11/09/2026, Finalizar contagem abre conferencia e ajusta saldos ao confirmar, com recursos proprios e historico descritos em `docs/CONTAGEM_ESTOQUE.md`. `#relatorios:orcamentos` lista orcamentos emitidos, com filtros e paginacao, reutilizando o PDF historico. Recursos novos: `estoque_contagem` e `vendas_orcamentos_relatorio`. Email oferece paginas distintas para backup ZIP, importacao de historico XML e recuperacao de conteudo; acesso ao backup exige `riob-email:backup`.

## Auditoria do menu (14/09/2026)

A auditoria do menu em 14/09/2026 restaurou atalhos operacionais omitidos de
Workflow, relatorios de Compras/Vendas Anual, importacao XML, configuracoes de
SIP/Vendas/modo completo e Monitor Automacao. Recursos e rotas existentes foram
preservados. O teste `tests/test_menu_pdf.py` da raiz compara todos os destinos
dos manifests com o menu do cliente; exclusoes de Cameras/ESXi e atalhos do
popup de Comunicacao sao explicitas. Ver `docs/MENU_RIO_BRANCO_PDF.md` na raiz.

## SELLOUT mensal: agenda e leitura manual

O comparativo anual usa `_vendas_anual_consultar_sql`: referencia independente
do vendedor/cliente, opcoes agrupadas e histograma por mes/litros. Preservar o
arredondamento Python por item, filtros combinados e ano parcial; nao voltar
a carregar todas as linhas em `_vendas_relatorio_base_rows` para esse relatorio.
Resumos compactos da base mensal possuem TTL de uma hora, sempre vinculados a
revisao da importacao, limite de 24 entradas e descarte por uso. Linhas brutas
continuam com cinco minutos. Ver `docs/API_E_DADOS.md`, testes de desempenho e
diagnostico de 24/09/2026 na raiz. Recurso de acesso permanece `vendas`.

Em 11/09/2026 o usuario definiu leitura mensal automatica somente as 08:00
(America/Sao_Paulo). Startup agenda a proxima ocorrencia, sem importar; o antigo
intervalo de 15 minutos nao se aplica ao mensal. O botao Ler pastas automaticamente
inclui TXT, PDF e SELLOUT mensal em qualquer horario. A varredura periodica TXT/PDF
nao deve disparar o mensal. Preservar o recurso `vendas`, a validacao do CSV e a
assinatura contra repeticoes; nao confundir consolidado mensal com confirmacao
diaria dos cards. Ver `docs/SELLOUT_AUTOMATICO.md`.

Em 09/10/2026 o SELLOUT mensal passou a unir obrigatoriamente os arquivos das
bases IND3 e INDB antes da substituicao da competencia. Preservar linhas de um
vendedor que apareca nas duas bases; eliminar somente linhas integralmente
identicas entre origens. A leitura e conjunta: ausencia, instabilidade ou
cabecalho divergente de qualquer fonte preserva a base anterior. A configuracao
Compose usa `RB_SELLOUT_M_HOST_DIR_IND3`, `RB_SELLOUT_M_HOST_DIR_INDB` e
`RB_SELLOUT_M_ARQUIVOS`; `RB_SELLOUT_M_ARQUIVO` permanece como compatibilidade
fora do Compose.

Em 09/10/2026 a tela Importar SELLOUT passou a exibir permanentemente a ultima
tentativa de TXT, PDF, SELLOUT IND3 e SELLOUT INDB. O backend persiste somente
metadados em `RB_DATA_DIR/vendas-diario-ultima-leitura.json`; leitura manual e
agendadores atualizam suas respectivas fontes. Preservar `ultima_leitura` nas
respostas de GET e POST, inclusive quando outra leitura estiver em andamento.
O pedido manual feito durante outra leitura deve permanecer na fila e executar
as quatro fontes ao liberar o lock. TXT/PDF sao caixas de entrada: com a limpeza
habilitada, remover somente arquivos integralmente processados ou ja importados;
preservar qualquer arquivo com erro. SELLOUT permanece somente leitura e nunca
deve ser removido. O acompanhamento leve usa
`GET /api/vendas/diario/status-leitura` sob a permissao individual de importacao.

Regra vigente desde 20/10/2026: Vendas Diario e todos os relatorios de vendas
usam exclusivamente `SELLOUT_D.CSV` unificado de IND3 e INDB. Ele contem a data
real e substitui tambem o `SELLOUT_M`; nao ler, importar, conciliar nem exibir
novos TXT ou PDF. Preservar tabelas e cards historicos, sem usa-los nos novos
calculos. A atualizacao manual e automatica valida as duas fontes `_D`. Uma
origem somente com cabecalho e valida quando a outra possui registros; bloquear
somente quando ambas estiverem sem registros ou alguma fonte/linha for invalida.
A carga acumula linhas novas nas competencias presentes, inclusive quando uma fonte entrega o
mes em recortes quinzenais. Nunca apagar a primeira carga ao ler outra do mesmo
mes. Coincidencias exatas com a base ou entre origens ficam pendentes na tela de
importacao: confirmar inclui a segunda ocorrencia e rejeitar preserva somente a
anterior, sempre com lote, usuario e horario auditaveis. `SELLOUT_M`, upload TXT
e carga/correcao PDF estao desativados.


## Auditoria de navegacao e tarefas (14/09/2026)

A auditoria de 14/09/2026 esta em `docs/AUDITORIA_NAVEGACAO_RIO_BRANCO.md` na raiz. Preservar as telas separadas de backup, base mensal, parametros de orcamentos, importacao de pontos de venda e cargas da semana. Os atalhos diretos de relatorios/frota devem abrir sua tarefa independentemente da navegacao anterior.

## Shell e identidade do deploy (15/09/2026)

O cabecalho compartilhado mantem o nome do contrato do deploy, usuario, marca e
Sair ao navegar. O proxy integra as paginas XML/Email como tarefas isoladas,
removendo a navegacao legada; links e formularios voltam pelo portal. Previews,
APIs e downloads nao recebem shell. Recursos de acesso permanecem nos manifests
e no servidor. Documentacao RioB fica em Documentos (`riob:config`); o antigo
modo completo redireciona para a aplicacao integrada. Ver README da raiz e
`tests/test_riob_xml_proxy.py`, `tests/test_header_navigation.py`.

## Product formula cost

`Gestao > Custo do produto` (`#custoProduto`) reuses active AGUA/PET/GFA stock
products. Water formulas omit syrup; PET/GFA use it. Recipe items must reference active stock product IDs, with manual quantities,
an optional provisional unit price while no usable invoice exists, and automatic last supplier NF-e purchase prices taking priority. One base syrup feeds reusable flavor recipes; each flavor records base litres, finished-beverage yield and flavor ingredients. Derive syrup cost per 1000 L as batch cost * 1000 / finished-beverage yield; never multiply by a second manual dose. PET and returnable finished products select the same flavor; bottle volume automatically determines the proportional amount, alongside package capacity, hot-water quantity/cost and presentation-specific ingredients. `Config > Rateio de custos de producao` stores shared labor, tax, energy, boiler/firewood, fuel, water and other standard costs as monthly values divided by reference volume, hourly values divided by productive capacity in L/h, R$/L or percentages of direct cost. Monthly fuel may use `mensal_horas`: divide by `horas_semanais * 52 / 12` (default 44 weekly hours) and then by productive capacity. Type `abastecimentos` automatically sums every completed fueling entry from the latest month containing data and divides it by monthly production volume; expose source month, entry count and fueled litres. Show boiler/firewood and fuel separately in the dashboard and recalculate through base, flavor, product and current overhead.
For a finished-product formula, presentation quantities are per one finished
bottle: normally one PET/bottle, one cap and one label. Convert that unit cost
to 1000 L with `1000000 / volume_ml`; do not ask operators for hundreds of caps.
Legacy unlinked items, missing yields/purchases and unknown package conversions remain pending. Calculate with Decimal on the server; do not infer real prices,
move stock or grant access automatically. Both proxy and blueprint enforce
`custo_produto`; optimistic revisions prevent silent overwrites. See
`docs/CUSTO_PRODUTO.md` for API, limits and tests.

`#custoProdutoDashboard` and `GET /api/custo-produto/dashboard` use the separate
`custo_produto_dashboard` read permission. Show only production items with a
saved formula. Cards show base/flavor syrups first, current overhead items next,
then Water, PET and Returnable grouped and colored by flavor. Display direct
cost without overhead and total with overhead per bottle/package, using current recipes/rateio and the
latest supplier purchase available through today; do not add daily or historical
views to this dashboard unless explicitly requested. Include per-bottle,
per-package and per-1000-L breakdowns of PET/bottle, cap, label and the other
presentation items. Flavor cards distinguish flavor-only cost from flavor plus
base per litre of finished beverage; the base card is per litre of pure syrup. `custo_produto_compras.py` resolves
confirmed stock links, typed input aliases or unambiguous exact names, excludes
internal transfers/discarded invoices and converts compatible units. Explicit
package capacity is required for unknown units. Treat supplier `ML` as a
thousand units only for piece descriptions such as caps, labels, preforms,
bottles and crown caps. Client/legacy prices are ignored.

For SPED items without an XML-confirmed link, prefer the explicit
`estoque_produtos.descricao_sped` maintained in Cadastros > Produtos. Match the
C170 description by normalized exact equality (case, accents and repeated
spaces are ignored), require it to be unique among active products, and expose
the linkage as `Descricao SPED informada no cadastro do produto`. Keep fuzzy
name/signature matching only as migration fallback for legacy products without
this field. Example: stock `Concentrado liquido para ref. framboesa` maps to
`CONCENTRADO P/REFRI FRAMBOESA BD25 C/C`.

`#relatorios:custo_produto` is the printable calculation-memory view named
Custo produto. It must reuse the dashboard endpoint and
`custo_produto_dashboard` permission. The PDF starts each flavor on its own
sheet and shows base syrup, flavor ingredients, presentations, packaging and
overhead. Every ingredient must preserve its server-calculated value and expose
whether it came from XML/NF-e, SPED or a provisional price, including invoice
number/date, purchase unit/value and the conversion applied. Reconcile 1,000 L,
litre, bottle and package totals. Filters affect products only; do not fork the
business calculation in the browser or grant formula-edit permission.

For SPED-only raw materials, a manual catalog name made of one distinctive
technical word may match a longer C170 description only when that whole word
identifies one active product. The Rio Branco legacy unit code `22` means sack
(`SC`). Never infer the sack capacity from C170: for example, NF 75506 exposes
DIATOMITA in sacks but no kg-per-sack value, so costing must request the real
kg/SC fraction before applying the fiscal price.
Truncated label descriptions may use the unique flavor plus pitch signature
(33.5 cm = 2 L, 23 cm = 600 ml, 16.6 cm = 200 ml). Preforms may use a unique
color/weight band signature (14-18 g = 200 ml, 20-30 g = 600 ml, 38-50 g =
2 L); legacy EFD unit `68` is a thousand units. Ambiguous catalog matches must
remain pending.

Custo do produto reaproveita os vinculos confirmados entre XML e estoque para
resolver ingredientes renomeados e consultar o ultimo valor sem exigir pedido
em Compras. Codigo/fornecedor ou codigo/descricao historica devem identificar
um unico produto. Acucar em venda a ordem entra na referencia; TO/tonelada
converte para kg e capacidade de saco ja cadastrada e reutilizada quando a
apresentacao confirmada corresponde. O catalogo identifica o recurso existente
`custo_produto` como Custo do produto: formulas, vinculo explicito pela descricao SPED do cadastro de produto, embalagens por unidade, conversoes XML, pacotes, valores provisorios, rateios, caldeira por hora e combustivel por 44 h semanais ou abastecimentos; dashboard conserva
`custo_produto_dashboard`. APIs e bloqueios individuais mantem a autorizacao,
sem novas concessoes. Detalhes e limites no documento CUSTO_PRODUTO.md do RioB.

Em 23/09/2026, GESTAO > Custos diarios por grupo (`#custoDiario`, recurso
`custo_diario`) passa a informar producao real, pessoal e despesas por grupo.
Dashboard de custo do produto mantem o recurso `custo_produto_dashboard` e
oferece apenas o custo padrao mais recente por garrafa e pacote. A apuracao
diaria permanece em sua funcao propria e nao aparece nesse dashboard.
Gastos compartilhados sao rateados pelos litros. Desperdicio vem exclusivamente
das faltas em contagens finalizadas, agrupadas por setor/grupo de estoque;
perdas especificas de producao ficam para uma etapa futura. As APIs
`/api/custo-diario` (GET/PUT) e `/api/custo-diario/dashboard` (GET) validam sessao,
recursos e bloqueios individuais; nao concedem acesso nem movimentam estoque.
Regras, snapshots e limites em `apps/riob/source/docs/CUSTO_DIARIO.md` na raiz.

## Sales report header and period (29/09/2026)

All five SELLOUT report tabs share one submenu/file row, RioB total/CLT/autonomous
sales cards, and inclusive date bounds that override the month when present.
Exception: Grupos Embalagem hides the RioB/CLT/autonomous cards and has no
month selector. Its shared dates, multi-seller selector, PDV and actions form
one desktop row. Seller selection uses the same checkbox-dialog pattern as the
group filter; repeated `vendedor` parameters are combined before PDV aggregation.
The full-width range summary precedes the period summary. Selecting one or more
sellers enables Ver PDVs; list and detail live only in a native modal dialog. Selecting
a row there updates detail without filtering the list. Clearing filters restores
the latest available month as dates. The existing vendas permission covers it.
Preserve the three existing autonomous sellers (Luis Carlos Pires, Norival
Vignoto, Luiz Humberto Vignoto, including the legacy Humbert spelling). Exclude
Balcao/Outros sellers from report calculations without deleting imported rows.
Keep Astuba 2L separate from ordinary PET 2L in prices and variations.
Exception requested on 02/10: packaging mix counts Astuba inside PET 2L and
all water as one group. Its Grupos button selects included groups, including
independent 600 ml/200 ml returnable exclusions. Filter before PDV aggregation
and include selection in both payload and HTTP cache keys; none selected means
empty results, missing selection means all. Other reports keep their taxonomy. Read current imported items for these reports rather than old persisted
summaries. Resource remains `vendas`; see `docs/API_E_DADOS.md` section 5.1.

The operational daily report is `#vendas:relatorio_diario` and
`GET /api/vendas/diario/relatorio`, using the same header and inclusive range
with seller/customer filters. It groups active TXT/PDF sales by day and seller;
keep the existing TXT precedence and logical deletion rules. The separate
`/api/vendas/diario/dashboard` always uses the current calendar month in
America/Sao_Paulo, ignoring historical date parameters. Both use `vendas` but
have independent menu denials. Legacy `#vendas:diario` still opens the Kanban.

The only sales-report navigation entry is Relatorios > RioB > Vendas. The six
tabs include the daily and annual reports. Child entries in the manifest use
`navigation_parent` to remain in the access catalog with their original keys,
but are omitted from the main menu, including for administrators. Direct links
still open the corresponding tab. Deploy the rebuilt RioB image along with the
portal; the live-mounted manifest alone cannot add a report to an older image.
For users allowed only a child tab, the single Vendas menu links to the first
allowed child, preserving access without granting the parent or sibling tabs.

## Stock losses (01/10/2026)

Estoque > Baixas por perda (`#estoque:perdas`, resource `estoque_perdas`)
records justified losses with a preview and an idempotent confirmation.
Reuse `_estoque_contagem_snapshot` and the canonical movement ledger; the
snapshot also exposes stock unit and group. Never subtract a loss twice during
the following count. Confirmation locks the ledger like inventory counts and
rejects stale balances/conversions. See `docs/BAIXAS_POR_PERDA.md` for schema,
authorization, APIs, audit fields and tests. No automatic permission grants.

## Seller PDV portfolios (03/10/2026)

Dados > Totais de PDVs por vendedor imports the coverage PDF's Total Clientes
column by seller code, with explicit review and atomic updates. Never sum city
rows or substitute Clients C/Compra. Mix percentages use the current imported
portfolio, independent of date/group/customer filters; missing/zero is pending.
Preserve original PDF and audit, optimistic concurrency, code-based identity
and cross-worker cache revision. Resource `vendas_pdvs` is separate from sales
report reading (`vendas`). See `docs/PDVS_POR_VENDEDOR.md`.

## Unified prices report (07/10/2026)

The preço med.varia tab now shows city/product minimum and maximum prices.
Keep RioB/CLT/autonomous totals beside the submenu on desktop, with dates,
refresh/clear, seller and group in the next row. No month selector, duplicated
period, seller or group columns. A row opens its PDVs in a native dialog;
average prices and local sorting by name/value live inside that dialog.

Use GET /api/vendas/relatorio with visao=precos_cidade and each authorized
report type. Drilldown requires detalhe=1 plus city/product/group and the
same effective dates/seller. Aggregate all eligible rows in SQL, never the
legacy limited sample. Average by net value/net quantity for those PDVs;
never average averages. Preserve independent variation/average permissions,
including server checks. origem=dashboard cannot authorize this new view.
Ignore stale loads and closed dialogs; compare import metadata for detail.
Keep old API/PDF/dashboard contracts. No permission grants or data migration.
See docs/ORDENACAO_PRECOS.md for eligibility, cache, API and tests.

## Annual sales ranking (08/10/2026)

The annual report shares the compact price-report header. One Clear filters
button clears dates/seller/customer. The ranking compares volume differences
in hectolitres, ascending/descending: sellers when all are selected, customers
when a seller is selected. Customer options must use the seller relationship
from grouped imported rows; changing sellers clears the previous customer.
Preserve the global reference and existing inclusive date/partial-year rules.
Do not replace per-item Python rounding by SQL SUM(litros)/100.

visao=anual_clientes on the typed annual GET adds ranking. detalhe=1 adds a
100-item page of sales for the selected entity, preserving filters and import
revision. Use SQL histograms and bound parameters; no full raw history load.
Annual report and dashboard now require their respective individual menu keys;
dashboard sends origem=dashboard, which cannot authorize ranking/detail.
Preserve grants and shared layouts. See docs/VENDAS_ANUAL_RANKING.md and tests.

## Maintenance TXT/CSV import (08/10/2026)

Gestao de Frota > Manutencoes accepts pipe, semicolon or tabular TXT/CSV notes
through a mandatory preview. Treat file contents only as data. Group rows by
document/date/vehicle reference, preserve row order and exact duplicates, and
never silently fix uncertain document numbers, illegible descriptions or
missing vehicles. The operator may edit supplier, select a vehicle or exclude a
document before creating pending entries. Final maintenance still requires the
existing conference/save flow.

The parser is `manutencao_txt.py`; preview/import routes are under
`/api/manutencoes/importacoes-txt`. Reimports are idempotent and confirmed notes
stay closed. The shared pending table records source type, filename, source
lines and warnings. Keep the existing `frota` resource and individual
`gestaofrota:manutencao` menu permission. See
`docs/IMPORTACAO_TXT_MANUTENCAO.md` for formats, limits and tests.

## Daily stock position report (22/10/2026)

Relatorios > Posicao de estoque do dia reconstructs opening balance, daily
entries, daily exits and closing balance from the canonical movement ledger,
grouped by the resolved product ID and current product/group mapping. Never
merge different registered product IDs only because their inferred names match;
labels, ingredients and beverages may share flavor/volume words. Always use an exclusive
next-day boundary so the selected date includes the whole day. Quantities are
base stock units; product rows also expose package/box conversion while group
totals remain in base units. Preserve the existing `estoque` resource and the individual
`relatorios:estoque_posicao_dia` destination; do not grant it automatically.
The JSON and PDF endpoints must share filters and totals. See
`docs/RELATORIO_POSICAO_ESTOQUE_DIA.md`.

## Stock document approval (22/10/2026)

Estoque > Aprovar XML e PDF (`#estoque:documentos`, resource
`estoque_documentos_aprovar`) is the explicit gate for XML entries, XML exits
and load PDFs from `RB_VENDAS_DIARIO_PDF_DIR`. Scanning the PDF directory may
prepare loads, freights and item conversions but must never move stock.
Changing a freight status must also leave the load pending. Only the confirm
endpoint records `carga_pdf_item` exits and its user/timestamp audit. Each
movement uses `cargas_estoque_itens.id` as `referencia_id`; never reuse the load
ID for every line because the movement ledger has a unique
`(referencia_tipo, referencia_id)` key.
Load the canonical balance snapshot once per approval transaction and reuse it
for every PDF line. On an HTTP/network failure, the UI must re-read the load
status before reporting failure because the database transaction may have
committed after the client connection ended.

Outgoing XML remains definitive. If `estoque_xml_frete_vinculos.carga_id`
already covers a PDF load, label the PDF `coberto_xml` and reject its stock
exit; never add XML and PDF quantities for the same load. Keep confirmation
idempotent and show package factor, canonical units, current balance and
projected balance before acceptance. See
`docs/APROVACAO_DOCUMENTOS_ESTOQUE.md`.

Pending PDF loads that are no longer needed may be logically rejected with a
required reason. Rejection must preserve the PDF/load/item records, create no
stock movement, record actor/timestamp/reason and prevent later confirmation,
including after another shared-folder scan. Already lowered or XML-covered
loads cannot be rejected; rejected loads remain available through the audit
filter.
