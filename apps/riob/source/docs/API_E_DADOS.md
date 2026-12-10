# API e Modelo de Dados do Sistema RioBranco

Baixas justificadas de estoque: `estoque_perdas` e `/api/estoque/perdas`, com
recurso proprio `estoque_perdas`, conferencia, confirmacao idempotente e saida
no livro existente. Esquema e contrato em [Baixas por perda](BAIXAS_POR_PERDA.md).

As superficies complementares de logistica XML/frete, rastreabilidade, pontos
de venda, caches, escala, rotas de cargas, agente e blueprints legados estao
inventariadas em `ROTAS_E_RECURSOS_COMPLEMENTARES.md`.

## 1. Objetivo

Este documento consolida:

- convencoes da API
- dominios funcionais e endpoints
- exemplos de payload
- modelo de dados principal
- observacoes de integracao e persistencia

## 2. Convencoes da API

### 2.1 Formato

- API HTTP JSON
- respostas de arquivo quando aplicavel, como PDF, SQL, certificados e scripts

### 2.2 Cache

Todas as rotas `/api/*` recebem cabecalhos `no-store/no-cache` no backend.

Atualizacao operacional importante:

- o mesmo tratamento agora tambem cobre `/`, `/RioBranco.html`, `/script.js` e `/style.css`
- isso reduz risco de o navegador manter frontend antigo logo apos deploy ou rebuild do container

### 2.3 Identificacao do usuario

O frontend envia cabecalhos como:

- `X-Usuario-Id`
- `X-Usuario-Nome`
- `X-Usuario-Login`
- `X-Usuario-Logado`

Eles sao usados para contexto operacional, chat, SIP e logs.

### 2.4 Erros

Padrao mais comum:

```json
{ "erro": "mensagem" }
```

## 3. Dominios da API

```mermaid
flowchart TD
    API[API RioBranco] --> CORE[Status e sistema]
    API --> AUTH[Login e usuarios]
    API --> OPS[Fretes e devolucoes]
    API --> EST[Estoque e NF-e]
    API --> FROTA[Frota e abastecimento]
    API --> CHAT[Chat]
    API --> SIP[SIP e certificados]
    API --> COM[Comissao]
    API --> VEN[Vendas e cache]
    API --> MON[Monitores proxied]
```

## 4. Autenticacao e sessao

### 4.1 `POST /api/login`

Funcao:

- autentica o usuario do sistema
- aceita hash moderno e fallback para senha legada em texto
- quando detecta senha legada, faz upgrade para hash
- tenta completar `sip_senha` quando possivel

Payload:

```json
{
  "login": "usuario",
  "senha": "senha-do-usuario"
}
```

Resposta:

```json
{
  "ok": true,
  "usuario": {
    "id": 1,
    "nome": "Renan",
    "login": "renan"
  }
}
```

Observacao critica:

- `usuarios.senha` e a senha do sistema
- `sip_senha` e outra credencial, usada no SIP

## 5. Status, sistema e utilitarios

### Endpoints

- `GET /api/status`
- `GET /api/monitor_boot`
- `GET /api/dashboard`
- `GET /api/dashboard_estoque`
- `GET /api/dashboard_frota`
- `GET /api/frota_resumo`
- `GET /api/frota_historico/<veiculo_id>`
- `GET /api/frota_relatorio/consumo-rodagem`
- `GET /api/frota_relatorio/mensal`
- `GET /api/frota_relatorio`
- `GET /api/relatorio`
- `GET /api/backup`
- `GET /api/backup/full`
- `GET /api/logs_exclusoes`

### `GET /api/status`

Retorna:

- disponibilidade da API
- conectividade com banco
- conectividade com ESXi
- estado dos apps auxiliares
- estado do SIP
- status das cameras cadastradas

### `GET /api/backup`

Retorna:

- arquivo SQL do dump
- cabecalhos com nome e caminho armazenado

Uso esperado:

- backup rapido do MariaDB
- restore automatico por `db-restore`
- sincronizacao producao -> homologacao

### `GET /api/backup/full`

Retorna:

- pacote `backup_full_YYYYMMDD_HHMMSS.tar.gz`
- `manifest.json`
- `db/backup.sql`
- `app_data`
- `cameras_data`
- `relatorios`

Uso esperado:

- recuperacao em outra VM
- migracao completa de ambiente
- contingencia quando tambem e necessario preservar fotos, anexos, PDFs, XML/cache, uploads/configuracoes locais e dados do monitor de cameras

## 5.1 Vendas e cache de importacao

Endpoints:

- `GET /api/vendas/relatorio`
- `GET /api/vendas/config`
- `PUT /api/vendas/config`
- `POST /api/vendas/cache/importar`
- `PUT /api/vendas/cache/<id>/ativar`
- `DELETE /api/vendas/cache/<id>`

Objetivo:

- ler o CSV externo da pasta `Relatorios`
- importar os dados do CSV para tabelas persistentes no MariaDB
- permitir importacao manual de um novo CSV pela tela `Config -> Vendas`
- reaproveitar o import ativo nas consultas seguintes sem reler o CSV bruto
- manter uma lista dos relatorios importados e qual deles esta em uso
- expor no relatorio agrupadores consolidados por vendedor, cidade e produto
- filtrar o resumo mensal por cliente e disponibilizar o comparativo anual de
  volume com `tipo_relatorio=percentual_vendas_anual`, incluindo diferenca em
  hectolitros, percentual e classificacao de acrescimo/decrescimo por mes
- aplicar `vendedor` e `cliente` tanto no relatorio anual quanto no dashboard
  correspondente; em ano ainda aberto, comparar somente ate o ultimo mes com
  dados, sem tratar meses futuros como queda
- expor uma camada de configuracao pronta para futura troca da fonte para Firebird

Campos principais da configuracao:

- `habilitado`
- `source_type`
- `csv_dir`
- `active_cache_id`
- `firebird_host`
- `firebird_port`
- `firebird_database`
- `firebird_user`
- `firebird_password`
- `firebird_query`

Observacoes:

- o modo funcional atual e `csv_relatorios_dir`
- em homologacao/producao, a pasta `Relatorios/` precisa estar montada no container `app` para que `Importar do diretorio` leia o CSV atualizado do host
- o arquivo `Relatorios/config-rel-vendas` contem regras operacionais da importacao do CSV e agora faz parte da assinatura do cache; se ele mudar, o proximo import gera um novo cache
- as regras aplicadas hoje normalizam os grupos de embalagem, descartam registros como `52 - Materiais` e `003 - Vasilhames` e ignoram colunas fora do conjunto necessario do cache; quando a mesma coluna aparece nas listas de uso e descarte, o descarte vence
- o modo `firebird` ja existe na configuracao, mas esta reservado para a integracao futura
- cada importacao gera um registro identificavel por `id`, com `source_path`, `rows_importadas`, `importado_em` e os itens persistidos em `vendas_relatorio_itens`
- o endpoint `PUT /api/vendas/cache/<id>/ativar` define qual import passa a ser usado pelo relatorio de vendas
- `GET /api/vendas/config` tambem devolve `regras_importacao`, usado pela tela `Config -> Vendas` para documentar no proprio sistema quais grupos e descartes estao ativos

### Cabecalho e periodo dos relatorios (29/09/2026)

As cinco abas (Bonificacoes, Variacao de Preco, Grupos Embalagem, Preco Medio e
Vendas Anual) compartilham submenu e nome do arquivo na primeira linha, sem o
titulo redundante Vendas. O cabecalho mostra RioB (valor total), CLT e Autonomos, exceto em Grupos Embalagem.
`cabecalho_resumo` soma `valor_venda` ajustado pela regra existente de bonificacao;
nao representa valor liquido. RioB corresponde a CLT + Autonomos. As selecoes de
vendedor/cliente e periodo tambem se aplicam a esses totais.

Em Bonificacoes, os tres totais ficam ao lado do submenu. Datas, Atualizar
relatorio, Limpar filtros, mes, vendedor e cliente ocupam uma unica linha no PC.
Os indicadores acima da tabela tambem permanecem em uma linha e omitem o card
Periodo, ja representado pelos filtros. Em larguras menores os controles e cards
voltam a quebrar em linhas para preservar a leitura.

`data_inicio` e `data_fim` sao inclusivas e podem ser usadas individualmente.
Quando informadas, prevalecem sobre `mes`, inclusive entre meses diferentes.
Datas invalidas ou intervalo invertido retornam 400 na API e no PDF de preco
medio. Sem intervalo, as abas mensais usam o mes selecionado/ultimo disponivel;
preco medio e o cabecalho anual usam a base ativa completa. O comparativo anual
mantem seus dois anos de referencia e a regra de ano parcial dentro do filtro.
O intervalo permanece ao trocar de aba e e enviado tambem ao PDF.

Os tres autonomos existentes foram preservados: Luis Carlos Pires, Norival
Vignoto e Luiz Humberto Vignoto. A grafia legada Luiz Humbert Vignoto identifica
a mesma pessoa em Python e SQL. Nao foi necessario criar novo cadastro, pois a
identificacao anterior foi localizada. Vendedores identificados como Balcao
(com ou sem acento) e Outros ficam fora dos calculos, opcoes e detalhes dos
relatorios SELLOUT; os registros importados permanecem preservados.

Astuba 2L constitui grupo separado de PET 2L nos precos medios, variacoes e
mix de embalagens, incluindo o PDF (excecao de 02/10 para o mix abaixo). Consultas usam os itens ja importados e
agregacoes por periodo, sem exigir reimportacao ou reutilizar resumos persistidos
antigos nessas abas. Cabecalho e opcoes compactas respeitam a revisao da base e
o limite do cache. Respostas antigas nao sobrescrevem a aba/filtro mais recente.

O recurso continua `riob:vendas`, identificado em Config > Usuarios e acessos
como relatorios mensais/anuais por periodo, RioB/CLT/autonomos e importacoes.
O proxy continua validando sessao, contrato e bloqueios individuais, inclusive
para acesso direto ao PDF. Nenhuma permissao foi concedida automaticamente.

Validacao: `test_vendas_relatorios_periodo.py`, `test_vendas_relatorio_anual.py`
e `test_vendas_relatorios_performance.py` no RioB, mais
`tests/test_vendas_reports_access.py`, `tests/test_vendas_reports_frontend.js` e
`tests/check_vendas_reports.py` na raiz. A integracao MariaDB usa tabelas
temporarias com dados sinteticos; o teste visual usa respostas simuladas.

### Grupos de embalagem: periodo e popup de PDVs (02/10/2026)

A aba omite os totais RioB/CLT/Autonomos e o seletor de mes. Datas inicial/final,
selecao de vendedores, PDV, Atualizar relatorio e Limpar filtros ficam juntos no desktop e
se reorganizam no celular. Resumo por Faixa ocupa toda a largura; Resumo do
periodo vem abaixo. O intervalo pode abranger varios meses, com limites inclusivos.
Sem datas, a API conserva o ultimo mes disponivel, que a tela apresenta como
intervalo explicito; Limpar filtros restaura esse padrao e remove vendedores/PDV.
Nao envia um mes herdado de outra aba. Trocar a selecao de vendedores limpa o
PDV anterior. O filtro envia uma ocorrencia de `vendedor` por chave selecionada;
ausente inclui todos e presente vazio nao inclui nenhum.

Ver PDVs aparece ao selecionar um ou mais vendedores e fica disponivel apos carregar o
relatorio. Abre um dialogo com PDVs do filtro e Detalhe do PDV; clicar em um
cliente mostra seus grupos sem alterar filtros nem reduzir a lista. Fechar ou
Escape retorna ao relatorio. Atualizar filtros fecha o popup, evitando detalhes
antigos. O texto do popup identifica vendedor e periodo.

O botao Grupos ao lado do PDV abre a selecao multipla. O parametro opcional
`grupos` envia nomes separados por virgula; ausente inclui todos, vazio nao
inclui nenhum. A filtragem acontece antes de acumular PDVs, notas, itens e
faixas, preservando a combinacao com vendedor/PDV/datas. PDVs sem compras nos
grupos selecionados nao entram nos totais, mas permanecem no seletor para que
um filtro de PDV nao seja apagado silenciosamente. Selecionar todos ou Limpar
filtros restaura o conjunto completo. O popup de PDVs identifica a selecao.

Taxonomia exclusiva desta projecao: PET 2L inclui Astuba; agua com/sem gas e
um unico grupo; PET 600 ml, PET 200 ml, 600 ml retornavel e 200 ml retornavel
permanecem separados. A selecao de vendedores e grupos integra as duas chaves
de cache (rota e payload), sem reimportar ou modificar itens. Precos/variacoes preservam Astuba
separada. Testes de agregacao e cache: `test_vendas_mix_grupos.py`.

Reutiliza GET /api/vendas/relatorio?tipo_relatorio=grupos_embalagem e o recurso
`riob:vendas`; o catalogo explicita filtros de vendedores/grupos e PDVs em
popup, preservando destinos, chaves, concessoes e os bloqueios de
sessao/contrato/recurso no servidor. Nao cria rota.
Validacao visual e interativa: `tests/check_vendas_reports.py`; autorizacao:
`tests/test_vendas_reports_access.py`.

Validado em 02/10/2026: cinco testes de filtro/cache/rota, cinco de acesso,
cinco de periodo (incluindo SQL real em tabelas temporarias) e navegador em
PC/celular aprovados. Aplicado localmente com `./up.sh`; arquivos HTML, JS,
CSS e servidor no container conferem com o workspace. HTTPS entrega o botao
Grupos e a API retorna as seis categorias esperadas, Astuba dentro de PET 2L,
Agua unica e zero PDVs para selecao vazia. Healthcheck do portal aprovado.
Sem commit/push ou deploy Render nesta alteracao. A resposta externa que citava
`agents/riob/...` e `docker-compose-reborn-deploy.yml` nao correspondia a
arquivos existentes neste checkout; o caminho real segue `apps/riob/source`.

Atualizado em 17/10/2026: o filtro de vendedor de Grupos Embalagem passou a
aceitar selecao multipla no mesmo padrao de checkboxes do filtro Grupos. A API
aceita parametros `vendedor` repetidos, diferencia todos/nenhum e soma a
carteira apenas dos vendedores selecionados. Foram aprovados sete testes do mix,
sete da carteira de PDVs, nove de acesso, seis regras de periodo/cache (quatro
integracoes SQL opcionais ficaram ignoradas) e a validacao visual em PC/celular.
Esta atualizacao nao executou commit, push, rebuild da pilha local ou deploy.

### Vendas Diario em Relatorios e dashboard do mes atual (29/09/2026)

Validacao local em 29/09: portal e RioB reconstruidos com `./up.sh`; navegador
HTTPS confirmou a entrada unica Vendas, as seis abas com respostas 200, o link
direto do Diario, o intervalo historico e o dashboard limitado ao mes corrente,
sem erros JavaScript. Testes de menu e autorizacao: 27 aprovados, incluindo
usuarios com apenas uma aba liberada. A aplicacao desse ultimo ajuste foi
bloqueada em 29/09 pelo compartilhamento `/media/serverwin` indisponivel
(`Host is down`). Em 01/10/2026, com o compartilhamento disponivel, `./up.sh`
concluiu a atualizacao local. Os 27 testes passaram novamente, assim como os
cinco testes de acesso executados diretamente na imagem reconstruida. Os
arquivos de codigo do portal e do RioB em execucao correspondem ao workspace;
o healthcheck HTTPS retorna 200. O navegador confirmou menu unico, abertura
do Diario por clique e link direto, sem erros JavaScript; o dashboard retornou
01/10 a 31/10 mesmo com parametros historicos. Nao houve commit/push desta alteracao.

`Relatorios > RioB > Vendas` concentra as seis abas, incluindo Vendas Diario
e Vendas Anual, sem atalhos duplicados no menu principal. O link direto
`#vendas:relatorio_diario` abre a mesma aba Vendas Diario. Reutiliza o cabecalho com
RioB (valor bruto total), CLT e Autonomos ao lado do submenu. No desktop, datas,
Atualizar relatorio, Limpar filtros, vendedor e cliente formam uma unica linha.
O resumo imediatamente acima da tabela tambem usa uma linha e nao repete o
periodo, pois o intervalo ja esta visivel nos filtros. No celular, cabecalho,
filtros e indicadores se reorganizam em varias linhas.
A tabela agrupa por dia e vendedor, com pedidos, volumes, bonificacao e liquido;
vendedor e cliente sao filtros adicionais. O diario consulta TXT/PDF operacionais
em `vendas_diario_pedidos`, enquanto os demais relatorios usam a base SELLOUT.
Nao mistura essas duas fontes nem importa documentos ao abrir a tela.

- `GET /api/vendas/diario/relatorio`: `data_inicio`/`data_fim` inclusivas,
  `vendedor` (codigo) e `cliente`. Sem datas, usa o mes corrente; somente um
  limite informado deixa o outro aberto. Intervalos invalidos retornam 400.
- `GET /api/vendas/diario/dashboard`: sempre usa o primeiro e ultimo dia do mes
  corrente em America/Sao_Paulo, inclusive se a URL informar datas historicas.
  Mantem filtro de cliente; os seletores de datas foram retirados do dashboard.

Ambos reutilizam a mesma consulta e regras de volumes/bonificacao por pedido.
TXT prevalece sobre PDF da mesma data/vendedor; cards excluidos e fontes de
cards principais excluidos nao participam. Somente vendas positivas com valor
maior que zero entram nos totais. Balcao/Outros ficam fora tambem das opcoes.
Os tres autonomos usam a classificacao compartilhada com os demais relatorios.
Os nomes dos arquivos correspondem as fontes efetivamente incluidas no filtro.

O recurso continua `riob:vendas`. O catalogo de Config > Usuarios e acessos
inclui o atalho diario nos perfis Rio Branco e Nanotech; bloqueios individuais
do relatorio e dashboard sao independentes e verificados no proxy. URLs
`#workflow:vendas_diario` e aliases antigos `#vendas:diario` continuam no Kanban.
Nao houve alteracao de schema, importacao, sessao ou concessao de permissoes.

Testes: `test_vendas_diario_relatorio.py` valida periodo, fuso, agregacao diaria,
fontes, exclusoes, filtros e bonificacao com MariaDB isolado;
`tests/check_vendas_reports.py` cobre seis abas, link direto e dashboard sem
intervalo; `tests/test_vendas_reports_access.py` verifica acesso e bloqueios.

### Desempenho dos relatorios (24/09/2026)

O comparativo anual consulta a referencia e as opcoes agrupadas no banco e le
um histograma de volume por mes, aplicando vendedor/cliente no SQL. A conversao
para hectolitros conserva o arredondamento Python de cada item, inclusive
valores negativos e empates; nao equivale a dividir a soma bruta por 100.
O ano parcial continua limitado ao ultimo mes da base, independente do filtro.
As datas inicial/final continuam inclusivas. Opcoes incluem clientes reais pela
chave normalizada, corrigindo a lista anteriormente reduzida a "SEM CLIENTE".

O mensal filtrado deixa de calcular agregacoes SQL que eram sobrescritas pelo
agrupamento dos detalhes. Formulas, totais e limite dos detalhes sao preservados.
O mensal sem filtro reutiliza as somas por vendedor para o total financeiro;
uma consulta estreita conserva as contagens distintas de clientes e notas.
O resumo busca apenas os 15 campos utilizados e reutiliza a classificacao de
vendedores em um cache limitado a 512 pares de nome/chave.
Consultas de metadados de importacao deixam de transferir os quatro JSONs de
relatorios; esses documentos continuam sendo lidos somente quando necessarios.

Resumos compactos, lista de meses e opcoes anuais da base mensal continua podem
ser reutilizados por ate uma hora. A assinatura, quantidade e data de atualizacao
da importacao continuam na chave: uma nova importacao invalida o resultado em
todos os processos. O cache mantem no maximo 24 entradas, com descarte por uso
menos recente. Linhas brutas e importacoes legadas conservam TTL de cinco minutos.

Na tela, a lista de meses e compartilhada por consultas simultaneas durante
60 segundos e invalidada ao atualizar a configuracao/importacao. Falhas permitem
nova tentativa. Respostas antigas nao substituem o filtro mensal/anual mais
recente. Rotas e recurso `riob:vendas` permanecem os mesmos, agora identificados
no catalogo como vendas, relatorios mensais/anuais e importacoes. Nao ha concessao
automatica nem alteracao dos bloqueios individuais do portal.

Testes: `tests/test_vendas_relatorio_anual.py`,
`tests/test_vendas_relatorios_performance.py` no RioB, e
`tests/test_vendas_reports_access.py`/`tests/test_vendas_reports_frontend.js` na
raiz. A integracao SQL opcional (`RB_REPORT_TEST_MYSQL=1`) usa somente tabelas
temporarias da conexao, sem modificar as tabelas operacionais.

### 5.1.1 Pedido / orcamento de vendas

Endpoints:

- `GET /api/vendas/orcamentos/config`: parametros e produtos PET/GFA do cadastro canonico
- `PUT /api/vendas/orcamentos/config`: altera percentuais, precos, categorias e produtos ativos; exige perfil `admin` do portal
- `GET /api/vendas/orcamentos`: lista as emissoes recentes
- `POST /api/vendas/orcamentos`: recalcula no backend, grava o pedido e os valores historicos
- `GET /api/vendas/orcamentos/<id>`: consulta o pedido completo
- `PUT /api/vendas/orcamentos/<id>`: edita e recalcula o mesmo pedido; permitido ao vendedor responsavel ou a um administrador do portal
- `GET /api/vendas/orcamentos/<id>/pdf`: abre o PDF imprimivel com pedido e memoria de calculo

Parametros iniciais migrados de `CalculoVendas.xlsx`:

- bonificacao PET: `15%`
- terco da bonificacao: `33%`
- preco da bonificacao: `R$ 46,60`
- preco seco retornavel: `R$ 44,00`
- preco seco PET: `R$ 30,00`
- preco inicial de venda retornavel: `R$ 46,60`
- preco inicial de venda PET 2 L: `R$ 32,45`
- PET 600 ml e PET 200 ml iniciam sem preco porque a planilha de origem nao os informa; precisam ser preenchidos antes de usar esses itens

Memoria de calculo:

- `quantidade_pet = PET 2 L + PET 600 ml + PET 200 ml`
- `quantidade_bonificacao = quantidade_pet * percentual_bonificacao`
- `valor_bonificacao = quantidade_bonificacao * preco_bonificacao`
- `valor_terco = valor_bonificacao * percentual_terco`
- `valor_liquido = valor_bruto - valor_bonificacao`
- `valor_real = valor_liquido + valor_terco`
- `valor_seco = quantidade_retornavel * preco_seco_retornavel + quantidade_pet * preco_seco_pet`
- `diferenca_total_real = valor_seco - valor_real`; no exemplo, `38.040,00 - 36.442,03 = 1.597,97`
- `percentual_total_real = 100 - ((valor_real * 100) / valor_seco)`; no exemplo da planilha, `100 - ((36.442,03 * 100) / 38.040,00) = 4,20%`

Regras de persistencia:

- o vendedor vem exclusivamente dos cabecalhos `X-Usuario-*` enviados pelo portal; nao existe login proprio no RioB
- os produtos sao referencias a `estoque_produtos`; nao ha segundo cadastro mestre
- cada emissao copia nome, categoria, unidade, preco, parametros e totais para que mudancas futuras em `Config -> Vendas` nao alterem PDFs antigos
- o frontend calcula para resposta imediata, mas o valor oficial sempre e recalculado pelo backend com arredondamento financeiro

## 5.2 Estoque, NF-e e OCR por foto

Endpoints:

- `POST /api/estoque/nfe/preview`
- `POST /api/estoque/nfe/preview_dfe`
- `POST /api/estoque/nfe/import`
- `POST /api/estoque/nfe/ocr`
- `POST /api/estoque/nfe/ocr_itens`
- `POST /api/estoque/nfe/azure_itens`
- `POST /api/nfe/df-e/consultar_chave`

Objetivo:

- manter o fluxo principal da NF-e pela chave e pelo DF-e
- aceitar XML/PDF como contingencia
- oferecer OCR por foto da DANFE para extrair chave de acesso e campos basicos quando o codigo de barras nao estiver legivel

Observacoes:

- `POST /api/estoque/nfe/ocr` recebe uma imagem em `multipart/form-data`, campo `arquivo`
- `POST /api/estoque/nfe/ocr_itens` recebe uma foto focada na grade dos produtos e devolve um `preview` com `codigo_produto_nfe`, `nome_produto`, `quantidade` e `valor_unitario`
- `POST /api/estoque/nfe/azure_itens` envia a imagem ao Azure Document Intelligence e devolve um `preview` pronto para a confirmacao no estoque
- o OCR de itens prioriza `RapidOCR` no backend e usa `tesseract` apenas como contingencia
- como alternativa de alto desempenho, a tela de estoque tambem aceita uma foto local apenas como apoio visual para digitacao manual dos itens, sem nova rota de backend
- o app Android complementar reaproveita `POST /api/estoque/nfe/import`, enviando um `preview` JSON ja estruturado com os itens reconhecidos no aparelho
- a resposta devolve `chave_acesso`, `numero_nota`, `serie`, `data_emissao`, `emitente_nome`, `emitente_cnpj`, `valor_total`, `texto_bruto` e `warnings`
- o OCR e assistido: ele preenche campos para conferencia, mas nao substitui o XML oficial nem a consulta DF-e
- no modo `portal_assistido`, a URL da consulta publica pode ser aberta ja com a chave bipada no parametro `nfe`, reduzindo o fluxo operacional para resolver o `reCAPTCHA` e acionar o bookmarklet de retorno
- o endpoint de retorno do bookmarklet continua sendo `POST /api/estoque/nfe/portal_retorno`, usado para transformar o HTML da consulta publica em `preview` de NF-e

## 6. Usuarios e cadastros

### 6.1 Usuarios

Endpoints:

- `GET /api/usuarios`
- `POST /api/usuarios`
- `GET /api/usuarios/<id>`
- `PUT /api/usuarios/<id>`
- `DELETE /api/usuarios/<id>`

Campos principais:

- `nome`
- `login`
- `senha`
- `ativo`
- `codbar_modo`
- `sip_habilitado`
- `sip_usuario`
- `sip_senha`
- `sip_ramal`

Exemplo de criacao:

```json
{
  "nome": "Renan",
  "login": "renan",
  "senha": "teste123",
  "codbar_modo": "camera",
  "sip_habilitado": true,
  "sip_usuario": "renan",
  "sip_senha": "teste123",
  "sip_ramal": "1000"
}
```

Regras:

- `login` deve ser unico
- `codbar_modo` aceita `bip` ou `camera`
- sem `sip_ramal`, o sistema pode gerar automaticamente um ramal interno
- sem `sip_senha`, o sistema tenta usar a senha informada no fluxo de criacao/login

### 6.2 Cadastros genericos

Entidades permitidas pelas rotas genericas:

- `cargas`
- `motoristas`
- `veiculos`
- `conferentes`

Endpoints:

- `GET /api/<tabela>`
- `POST /api/<tabela>`
- `PUT /api/<tabela>/<id>`
- `DELETE /api/<tabela>/<id>`

Observacao:

- `veiculos` tem tratamento especial para `placa`, `modelo`, `km_atual`, `intervalo_manut_km`, `intervalo_oleo_km`
- `motoristas` continua sendo o nome tecnico da rota e da tabela, mas a funcao operacional agora e de cadastro de colaboradores
- `cargas` ganhou apoio para importacao de CSV com agrupamento por veiculo, persistindo `veiculo_numero`, `origem_csv`, totais consolidados e as linhas brutas da importacao

### 6.2.1 Importacao de cargas

Endpoints:

- `POST /api/cargas/importar_csv`
- `GET /api/cargas/<carga_id>/detalhes`

Objetivo:

- importar o CSV externo da operacao em grupos por veiculo
- reaproveitar a mesma carga quando o mesmo veiculo aparece novamente no arquivo
- expor no detalhe da carga as linhas importadas, as cidades consolidadas e o frete vinculado

Observacoes:

- o nome exibido da carga/frete passa a ser consolidado com todas as cidades daquele veiculo quando existirem linhas suficientes para isso
- o frontend usa o numero do veiculo e a lista de cidades para montar os cards e a escala sem separar o mesmo veiculo em cards diferentes
- a importacao atualiza os totais de registros, clientes distintos, quantidade, litros, peso e valor no proprio cadastro de carga

### 6.3 Configuracao NF-e

Endpoints:

- `GET /api/nfe/config`
- `PUT /api/nfe/config`

Campos principais:

- `habilitado`
- `modo_ativo`
- `consulta_url`
- `abrir_portal_ao_bipar`

Observacoes operacionais:

- quando `modo_ativo = portal_assistido`, o frontend pode abrir a consulta publica da Receita automaticamente apos a leitura da chave
- o portal assistido nao automatiza o `reCAPTCHA`; a automacao volta a atuar depois do retorno do HTML resumido via bookmarklet

## 6.4 Configuracao de cameras

Endpoints usados pelo cadastro e monitor:

- `GET /monitor/cameras/api/list`
- `POST /monitor/cameras/api/add`
- `POST /monitor/cameras/api/update`
- `POST /monitor/cameras/api/remove`
- `POST /monitor/cameras/api/restart`

Observacoes:

- o cadastro operacional das cameras fica em `Config -> Cameras`
- o monitor usa um grid lateral com ate `16` cameras clicaveis e player dominante na area restante da tela
- quando a origem e `rtsp`, o player tenta priorizar `TCP` no restart para dar mais estabilidade ao stream HLS no projeto
- `bloquear_notas_duplicadas`
- `destinatario_cnpj`
- `certificado_arquivo`
- `certificado_senha`

Modos suportados:

- `portal_assistido`
  - abre o portal oficial de consulta e depende de interacao humana para o reCAPTCHA

- `certificado_digital`
  - registra os dados de certificado/DF-e para integracoes assistidas futuras

Observacao importante:

- o passo a passo operacional completo desta area esta em `NFE_RECEITA_E_INTEGRACAO.md`

## 7. Fretes e devolucoes

### 7.1 Fretes

Endpoints:

- `GET /api/fretes`
- `POST /api/fretes`
- `PUT /api/fretes/<id>`
- `DELETE /api/fretes/<id>`

Campos principais:

- `nome`
- `motorista_id`
- `entregador_id`
- `veiculo_id`
- `carga_id`
- `status`
- `observacao`
- `data_carga`
- `km_atual`
- `peso`
- `qtd_entregas`

Regras operacionais recentes:

- `POST /api/fretes` cria o frete novo com status inicial `liberado`
- todo frete precisa ter motorista valido
- o frete pode seguir com o mesmo colaborador em `motorista_id` e `entregador_id` apenas quando ele estiver marcado tambem como entregador
- quando o motorista nao acumula entrega, o apoio precisa estar marcado como entregador ou ajudante; para operar sem pendencia de equipe, o apoio precisa cobrir a necessidade de entrega
- nos status `chegada`, `descarregado` e `liberado`, o backend bloqueia colaborador duplicado em dois veiculos ao mesmo tempo

Valores de `status` usados no sistema:

- `chegada`
- `descarregado`
- `liberado`
- `carregando`
- `carregado`
- `entregando`
- `retornando`
- `paradoVasio`
- `paradoCarregado`

### 7.2 Devolucoes

Endpoints:

- `GET /api/devolucoes`
- `POST /api/devolucoes`
- `PUT /api/devolucoes/<id>`
- `DELETE /api/devolucoes/<id>`
- `GET /api/devolucoes/<id>/fotos`
- `GET /api/devolucoes/fotos/<path>`

Campos principais:

- `frete_id`
- `veiculo_id`
- `conferente_id`
- quantidades por item
- observacoes por item
- `fotos`

Persistencia:

- metadados no banco
- arquivos de foto em disco

Fluxo:

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant API as Flask
    participant DB as MariaDB
    participant FS as Disco

    FE->>API: POST /api/devolucoes + arquivos
    API->>DB: INSERT devolucao
    API->>FS: salva fotos
    API->>DB: UPDATE campo fotos
    API-->>FE: id e lista de fotos
```

## 8. Estoque, NF-e e conferencia

O estoque possui as areas `Producao` e `Almoxarifado geral`. Producao e
subdividida em `Produtos` e `Materia-prima`: insumos usados em formula ficam em
materia-prima, enquanto materiais nao comercializados ficam no almoxarifado.
Os grupos sao cadastrados em `estoque_grupos`, com area, subgrupo, ordem e a
opcao `exibir_dashboard`. Os grupos padrao visiveis sao refrigerante descartavel
(`PET`), refrigerante retornavel (`GFA`), agua (`AGUA`), tampas (`TAMPAS`) e
pre-forma (`PREFORMA`); `OUTROS` inicia oculto. O dashboard aceita tambem novos
grupos configurados em `Cadastros > Grupos de estoque` e exibe somente produtos ativos e
cadastrados. Posicao e cadastro identificam os itens por `estoque_area`,
`estoque_subgrupo`, `grupo_nome`, `grupo_ordem` e `exibir_dashboard`.

### Endpoints

- `GET /api/dashboard_estoque`
- `POST /api/estoque`
- `GET /api/estoque`
- `GET /api/estoque/saldo`
- `GET|POST /api/estoque/grupos`
- `PUT|DELETE /api/estoque/grupos/<id>`
- `GET /api/estoque/produtos`
- `POST /api/estoque/produtos`
- `PUT|DELETE /api/estoque/produtos/<id>`
- `POST /api/estoque/produtos/<id>/ajuste`
- `GET /api/estoque/conferencias`
- `GET /api/estoque/conferencias/<id>`
- `GET /api/estoque/importacoes-xml`
- `POST /api/estoque/importacoes-xml/lote/preparar`
- `POST /api/estoque/importacoes-xml/descartar`
- `POST /api/estoque/importacoes-xml/confirmar`
- `POST /api/estoque/aprovacoes-pdf/sincronizar`
- `GET /api/estoque/aprovacoes-pdf`
- `GET /api/estoque/aprovacoes-pdf/<carga_id>`
- `POST /api/estoque/aprovacoes-pdf/<carga_id>/confirmar`
- `POST /api/estoque/aprovacoes-pdf/<carga_id>/rejeitar`
- `POST /api/estoque/nfe/import`
- `POST /api/estoque/conferencias/<id>/confirmar`
- `GET /api/nfe/config`
- `PUT /api/nfe/config`

### 8.1 Dashboard e movimentos de estoque

Campos principais de `estoque_movimentos`:

- `codigo_barras`
- `numero_nota`
- `nome_produto`
- `quantidade`
- `valor_unitario`
- `tipo_movimento`
- `origem_setor`
- `destino_setor`
- `referencia_tipo`
- `referencia_id`
- `usuario_registro`
- `data_registro`

Regras:

- `POST /api/estoque` cria uma movimentacao de `entrada` ou `saida`
- produtos faltantes podem ser auto cadastrados em `estoque_produtos`
- `GET /api/dashboard_estoque` retorna a projecao atual sem cache e a tela a
  consulta a cada cinco segundos; `GET /api/estoque/saldo` retorna o saldo
  consolidado por item
- o dashboard mostra uma linha canonica por produto e somente inclui produtos
  ativos, cadastrados e pertencentes a um grupo com `exibir_dashboard=1`; assim,
  movimentos historicos sem cadastro ativo nao recriam linhas excluidas
- o dashboard divide os produtos acabados em `retornaveis` (`GFA`) e
  `pet_agua` (`PET` e `AGUA`). Cada produto aparece uma vez com
  `vendas_semana`, `quantidade_atual`, `previsao_consumo_semana` e
  `sugestao_producao_semana`
- a previsao semanal converte para sete dias a maior referencia mensal
  disponivel entre o mesmo mes do ano anterior e a media de ate tres meses
  completos anteriores. A sugestao desconta o consumo ja observado na semana e
  o estoque disponivel; sem historico, usa o ritmo observado na semana
- cada mes historico escolhe uma unica importacao de vendas, priorizando o cache
  ativo e depois a importacao mais recente, para evitar duplicidade entre CSVs
  sobrepostos. Arquivos mensais antigos sem `data_ref` podem fornecer o mes pelo
  nome, como `Mes_junho2026`
- `GET /api/estoque/relatorio-comprometido` retorna os produtos reservados por
  cargas PDF ainda pendentes de baixa e aceita `data_inicio`, `data_fim`,
  `grupo_estoque` e `produto_id`. O consolidado inclui tanto as cargas legadas
  de `cargas` quanto os cards PDF do fluxo atual em `vendas_diario_kanban`. Um
  card atual permanece comprometido durante importacao/conferencia e, depois de
  enviado ao frete, enquanto o frete estiver em `chegada`, `descarregado`,
  `liberado`, `carregando` ou `carregado`. As datas usam a data da carga PDF;
  no legado, `created_at` e a contingencia. Cada produto inclui
  `data_comprometimento_inicio` e `data_comprometimento_fim`; a tela e o PDF
  usam esse intervalo compacto em uma unica linha, mantendo o detalhamento em
  `comprometimentos`
- quando um card do Vendas Diario combina TXT e PDF da mesma carga, o relatorio
  usa apenas os itens do TXT; o PDF e usado somente quando nao existe TXT ativo.
  Quantidades `CX`, `DZ`, `PT` e `UN` sao convertidas para a unidade canonica do
  estoque antes do comprometimento, evitando duplicidade e mistura de unidades
- `GET /api/estoque/relatorio-comprometido/pdf` aplica os mesmos filtros e gera
  o PDF imprimivel da aba `Relatorios > Estoque comprometido`
- `GET /api/estoque/relatorio-posicao-dia` aceita `data=AAAA-MM-DD` e o filtro
  opcional `grupo_estoque`. Retorna a posição reconstruída no fim do dia, com
  saldo inicial, entradas, saídas e saldo final por produto e por grupo.
  Linhas usam o cadastro canônico resolvido (`produto_id`) e incluem
  `pallet_meta`, fator e embalagem para exibir pacotes/caixas junto do total em
  unidades, sem unir descrições semelhantes de produtos distintos.
  `/api/estoque/relatorio-posicao-dia/pdf` gera o mesmo resultado para impressão.
  Ambos usam o destino individual `relatorios:estoque_posicao_dia` e o recurso
  existente `estoque`; detalhes em `RELATORIO_POSICAO_ESTOQUE_DIA.md`
- excluir um produto e uma operacao logica: `estoque_produtos.ativo` e os aliases
  em `estoque_produto_codigos` sao desativados, mas os movimentos permanecem
  preservados para auditoria
- `GET`, `POST` e `PUT /api/estoque/produtos` expoem `descricao_sped`. O campo
  opcional guarda a descricao literal do 0200/C170 para vincular compras SPED
  quando nao existe amarracao confirmada por XML. A API limita a 255 caracteres
  e rejeita a mesma descricao normalizada em dois produtos ativos
- grupos podem ser criados e ordenados pela tela `Cadastros > Grupos de estoque`; grupos
  padrao podem ser editados, mas nao excluidos, e grupos em uso precisam ter os
  produtos movidos antes da exclusao
- o inventario inicial deve usar `quantidade_atual` em
  `POST /api/estoque/produtos/<id>/ajuste`; o backend grava apenas a diferenca
  necessaria para que o saldo canonico consolidado passe a ser a contagem fisica
- os campos mensais continuam disponiveis na API para auditoria e
  compatibilidade, mas a tela principal apresenta a previsao semanal descrita
  acima

- bebidas sao consolidadas pela identidade canonica
  `grupo + sabor/familia + volume`, mesmo quando existem codigos ou descricoes
  duplicadas; a resposta informa `codigos_origem` e `itens_unificados`
- produtos acabados de producao dos grupos `PET` e `AGUA` aceitam amarracao de
  varios codigos por origem em `estoque_produto_codigos`: `nfe_entrada`,
  `sellout`, `nfe_saida` e `manual`. A origem participa da chave para que um
  mesmo numero usado por sistemas diferentes nao identifique o produto errado
- ao receber um codigo ainda sem amarracao, o backend usa como contingencia a
  identidade canonica de bebida e registra o novo alias no produto encontrado;
  agua com gas e agua sem gas possuem identidades distintas
- os saldos sao somados em unidades depois da conversao: pacote padrao e agua
  usam 12, PET 2 L usa 6, caixa retornavel 600 ml usa 24 e caixa retornavel
  200 ml usa 48
- as telas de estoque apresentam o saldo em duas linhas: a primeira mostra
  somente pallets e volumes intermediarios (pacotes ou caixas), ligados por
  `e`; a segunda mostra o total canonico integral em unidades. As unidades que
  nao completam um volume nao sao acrescentadas a primeira linha. Para manter
  cada linha compacta, a interface abrevia caixas como `cx` e unidades como
  `uni`. Capacidades:
  agua 150 pacotes x 12,
  PET 600 ml 132 x 12, GFA 600 ml 35 caixas x 24, PET 2 L 80 x 6,
  PET 200 ml 304 x 12, GFA 200 ml CX48 48 x 48 e CX24 60 x 24
- `GET /api/estoque` retorna o historico mais recente de movimentos

Exemplo de criacao manual:

```json
{
  "codigo_barras": "7890000000012",
  "numero_nota": "12345",
  "nome_produto": "Agua 20L",
  "quantidade": 10,
  "valor_unitario": 18.5,
  "tipo_movimento": "entrada",
  "origem_setor": "Fabrica",
  "destino_setor": "Almoxarifado"
}
```

### 8.2 Importacao de XML da NF-e e conferencia

Na tela `Compras > Importar XML`, a selecao em massa nao possui limite total.
As NF-e selecionadas sao divididas automaticamente em lotes tecnicos de ate
500 notas. A interface mostra o total processado, o lote atual, a quantidade de
lotes e a NF-e em andamento. Exemplo: `Importando 501 / 1500 notas - lote 2 de
3`.

A fila tambem pode ser filtrada pelo arquivo/lote de upload. Isso permite
selecionar somente as NF-e de um ZIP enviado por engano antes de usar
`Excluir da fila`, sem misturar outros envios feitos na mesma data.

`GET /api/estoque/importacoes-xml` informa `meta.lote_maximo`. Cada chamada de
`POST /api/estoque/importacoes-xml/lote/preparar` respeita esse tamanho; a tela
percorre todos os lotes antes de iniciar as confirmacoes.
Para evitar timeout em arquivos grandes, `meta.lote_recomendado` orienta a tela
a usar blocos menores (atualmente 100 NF-e), sem limitar o total selecionado.

A fila permite combinar busca textual com filtros de movimento, empresa,
destino, data, rota/frete, grupo de item, arquivo de importacao e classificacao.
A selecao em massa considera somente os registros visiveis. Durante a
preparacao, uma NF-e invalida nao interrompe as demais: notas validas continuam
e as notas com erro permanecem pendentes, com o motivo apresentado para revisao
ou envio a manutencao.

Fluxo principal:

- o operador bipa a chave de acesso se desejar validacao adicional
- envia o XML oficial em `POST /api/estoque/nfe/import`
- o backend parseia o XML, bloqueia duplicidade quando configurado e cria/atualiza uma `estoque_conferencia`
- cada item vai para `estoque_conferencia_itens` com `quantidade_conferida` inicial igual a quantidade da NF-e
- a conferencia e consolidada por `POST /api/estoque/conferencias/<id>/confirmar`

Campos principais de `estoque_conferencias`:

- `numero_nota`
- `chave_acesso`
- `serie`
- `emitente_nome`
- `emitente_cnpj`
- `destinatario_nome`
- `destinatario_cnpj`
- `data_emissao`
- `status`
- `origem_setor`
- `destino_setor`
- `arquivo_origem`
- `recebido_por`
- `confirmado_em`

Campos principais de `estoque_conferencia_itens`:

- `conferencia_id`
- `item_seq`
- `produto_id`
- `codigo_produto_nfe`
- `codigo_barras`
- `nome_produto`
- `unidade`
- `quantidade_nfe`
- `quantidade_conferida`
- `valor_unitario`
- `estoque_movimento_id`

Regras:

- a chave bipada, quando enviada, precisa bater com o XML importado
- notas ja consolidadas retornam conflito em nova importacao
- antes de qualquer movimento, uma ou varias notas podem ser excluidas da fila
  por `POST /api/estoque/importacoes-xml/descartar`; o descarte e logico,
  preserva o XML e a autoria para auditoria e bloqueia detalhe, preparo e
  confirmacao posteriores
- o descarte e recusado se algum item ja foi contabilizado, se a nota foi
  direcionada para manutencao ou se possui vinculo definitivo com frete
- a confirmacao consolida o transporte para o almoxarifado e grava as entradas correspondentes no estoque

### 8.3 Aprovação de XML e PDF compartilhado

`Estoque > Aprovar XML e PDF` reutiliza a fila de XML de entrada/saída e inclui
as cargas PDF de `RB_VENDAS_DIARIO_PDF_DIR`. Ler a pasta apenas prepara
`cargas_estoque_itens`; o saldo só muda no aceite do operador. A prévia informa
embalagens, fator, total em unidades e saldo projetado por produto.

Fretes que avançam para carregado/entrega não baixam mais a carga
automaticamente. Se uma NF-e de saída confirmada estiver vinculada à mesma
`carga_id`, o PDF fica como evidência `coberto_xml` e a API bloqueia a segunda
baixa. O acesso usa o recurso individual `estoque_documentos_aprovar` no proxy
e no servidor. Contratos, estados e auditoria estão em
`APROVACAO_DOCUMENTOS_ESTOQUE.md`.

Cada item aceito gera uma saída `carga_pdf_item`, referenciada pelo ID de
`cargas_estoque_itens`. Isso permite vários movimentos para a mesma carga sem
violar o índice único do livro de estoque e conserva a idempotência por item.
O saldo canônico é carregado uma vez por transação; se a conexão terminar antes
da resposta, o cliente consulta novamente o estado da carga para distinguir
falha real de uma baixa já confirmada no servidor.

Cargas PDF anteriores ao acerto podem ser rejeitadas com motivo obrigatório.
A rejeição é lógica e auditável (`estoque_rejeitado_em`,
`estoque_rejeitado_por`, `estoque_rejeitado_motivo`): ela retira o documento
da fila padrão, impede aceite posterior e não apaga a carga/PDF nem movimenta
saldo. O filtro `Rejeitados` mantém esses registros consultáveis.

### 8.4 Configuracao NF-e

Tabela principal:

- `nfe_config`

Campos:

- `habilitado`
- `modo_ativo`
- `consulta_url`
- `abrir_portal_ao_bipar`
- `bloquear_notas_duplicadas`
- `destinatario_cnpj`
- `certificado_arquivo`
- `certificado_senha`
- `updated_at`

Observacoes:

- `portal_assistido` e o modo padrao, voltado a abrir a consulta oficial da NF-e
- `certificado_digital` registra insumos para fluxos assistidos com certificado/DF-e
- a regra de duplicidade impacta tanto estoque quanto abastecimentos
- a operacao efetiva de entrada no sistema continua baseada no XML oficial da NF-e

## 8.1 Processos internos e gestao de compras

Processos internos usam `processos_tipos`, `processos_internos` e
`processos_historico`. O Kanban operacional possui os estados `solicitado`,
`analise`, `execucao`, `aguardando` e `concluido`; `cancelado` permanece no
relatorio. Exclusoes sao logicas e cada criacao, edicao e mudanca de status e
registrada no historico.

Compras usam `compras_solicitacoes` e `compras_historico`, com os estados
`solicitado`, `cotacao`, `aprovacao`, `pedido`, `aguardando`, `recebido` e
`cancelado`. Produtos, grupos e colaboradores sao os cadastros canonicos do
estoque/RioB. Fornecedores sao os mesmos de `gestor_email_fornecedores`;
`compras_fornecedor_config` e `compras_produto_config` guardam somente prazo,
estoque de seguranca, lote minimo, multiplo e demais parametros de compra. A
configuracao do fornecedor tambem guarda `representante_nome`, `telefone` e
`endereco`; o e-mail permanece no cadastro canonico. Esses dados aparecem no
botao `Contato` do popup da compra para o fornecedor selecionado e podem ser
editados e salvos ali sem alterar prazo, pedido minimo ou condicao de pagamento.
O Kanban operacional de compras fica em `Workflow -> Compras`; previsao e
importacao de documentos continuam no dominio `Compras`.

Cada produto de estoque possui `estoque_minimo`. O valor zero desativa o
gatilho; ao salvar o limite ou registrar uma movimentacao que deixe o saldo
igual ou abaixo de um limite positivo, o backend abre uma unica solicitacao
ativa em `compras_solicitacoes`, com `origem=estoque_minimo`, e registra a
criacao em `compras_historico`. A quantidade, em unidades canonicas, recompõe o deficit e respeita
`lote_minimo` e `multiplo_compra`; se o saldo estiver exatamente no limite,
solicita ao menos um multiplo. Enquanto existir compra ativa do produto, o
gatilho nao cria duplicata. Produtos acabados classificados em
`PRODUCAO/PRODUTOS` permanecem no planejamento de producao e nao geram compra
automatica.

Endpoints:

- `GET|POST /api/processos-internos`
- `PUT|DELETE /api/processos-internos/<id>`
- `GET|POST /api/processos-internos/tipos`
- `PUT|DELETE /api/processos-internos/tipos/<id>`
- `GET /api/processos-internos/relatorio`
- `GET /api/processos-internos/relatorio/pdf`
- `GET /api/dashboard_processos`
- `GET|POST /api/compras/solicitacoes`
- `PUT|DELETE /api/compras/solicitacoes/<id>`
- `GET /api/compras/previsao`
- `PUT /api/compras/produtos/<id>/config`
- `GET|POST /api/compras/fornecedores`
- `PUT|DELETE /api/compras/fornecedores/<id>`
- `PATCH /api/compras/fornecedores/<id>/contato`
- `GET /api/compras/relatorio`
- `GET /api/compras/relatorio/pdf`
- `GET /api/dashboard_compras`

A previsao de compra calcula a maior referencia entre o consumo do mesmo mes
do ano anterior e a media dos tres meses completos anteriores. Sem historico,
usa o ritmo observado na semana. A necessidade cobre o prazo de entrega e o
estoque de seguranca, desconta saldo e compras abertas e aplica lote minimo e
multiplo. Produtos acabados GFA/PET/AGUA continuam no planejamento de producao.
Marcar uma compra como recebida nao lanca estoque automaticamente.

## 9. Frota, abastecimentos e manutencao

### Endpoints

- `GET /api/abastecimentos`
- `POST /api/abastecimentos/liberar`
- `PUT /api/abastecimentos/<id>/abastecer`
- `PUT /api/abastecimentos/<id>`
- `POST /api/abastecimentos/<id>/importar_nfe`
- `DELETE /api/abastecimentos/<id>`
- `GET /api/abastecimentos/<id>/pdf`
- `GET /api/abastecimentos/importacoes-xml`
- `POST /api/abastecimentos/importacoes-xml/sincronizar`
- `POST /api/manutencoes`
- `GET /api/manutencoes`
- `POST /api/trocas_oleo`
- `GET /api/trocas_oleo`
- `POST /api/trocas_pneu`
- `GET /api/trocas_pneu`
- `POST /api/lavagens`
- `GET /api/lavagens`
- `GET /api/frota_resumo`
- `GET /api/dashboard_frota`
- `GET /api/frota_historico/<veiculo_id>`
- `GET /api/frota_relatorio/consumo-rodagem`
- `GET /api/frota_relatorio/mensal`
- `GET /api/frota_relatorio`

### `abastecimentos`

Campos principais:

- `veiculo_id`
- `km`
- `posto`
- `combustivel_tipo`
- `chave_acesso_nfe`
- `numero_nota`
- `emitente_nome`
- `valor`
- `quantidade_litros`
- `status`
- `data_liberacao`
- `data_abastecimento`

Regras:

- `liberar` cria o registro com status `liberado`
- `abastecer` conclui o registro como `abastecido`
- `veiculos.combustivel_padrao` aceita `diesel_s10` ou `diesel_500`
- veiculos Diesel S10 permitem lancamentos `diesel_s10` e `arla`
- veiculos Diesel 500 permitem somente lancamentos `diesel_500`
- quando o frontend nao envia o tipo, o backend usa o combustivel padrao do veiculo
- `PUT /api/abastecimentos/<id>` edita um lancamento concluido
- `POST /api/abastecimentos/<id>/importar_nfe` consome o XML da nota e preenche automaticamente combustivel, nota, emitente, litros e valor
- o PDF da requisicao pode ser regenerado via API
- ao concluir abastecimento, manutencao, troca, lavagem ou importacao de NF-e, o backend pode atualizar `veiculos.km_atual` quando o KM informado for maior

### Pendencias da importacao XML

O painel `Importar XML > Abastecimentos` lista os vinculos com status
`pendente` antes do historico geral. A rota
`GET|POST /importar-xml/abastecimentos/<xml_id>` permite:

- selecionar o veiculo correto
- corrigir KM, combustivel, quantidade, valor, data, posto e motorista
- salvar e executar novamente a sincronizacao com o modulo de frota
- ignorar itens que nao representam abastecimento, mantendo-os fora das
  proximas sincronizacoes automaticas

Ao finalizar, o vinculo muda para `criado` ou `vinculado`. Se alguma regra
continuar invalida, o registro permanece `pendente` e a tela apresenta o novo
motivo.

### `manutencoes`

Campos:

- `veiculo_id`
- `tipo`
- `km`
- `valor`
- `data_registro`

### `trocas_oleo`

Campos:

- `veiculo_id`
- `tipo`
- `km`
- `data_registro`

### `trocas_pneu`

Campos:

- `veiculo_id`
- `data_troca`
- `km`
- `marca`
- `valor_total`
- `quantidade`
- `localizacao_posicao`
- `localizacao_lado`
- `localizacao`
- `observacao_rodizio`

Observacao:

- a listagem calcula metricas como `km_rodado`, `km_por_pneu` e `custo_por_pneu`

### `lavagens`

Campos:

- `veiculo_id`
- `data_lavagem`
- `km`
- `local`
- `valor`
- `observacao`
- `data_registro`

### `GET /api/frota_relatorio/mensal`

Retorna o relatorio consultavel de abastecimentos do mes. Aceita `mes=AAAA-MM`
(mes corrente quando omitido) e `veiculo_id` opcional. A resposta contem os
totais do periodo, resumo por veiculo, opcoes do filtro e os lancamentos
detalhados.

A media de KM/L e ponderada: soma os quilometros validos entre abastecimentos
consecutivos e divide pelos litros dos abastecimentos que produziram essas
medicoes. O primeiro lancamento do mes usa o ultimo abastecimento anterior como
base, quando existente. ARLA aparece nos litros e custos, mas nao movimenta o
odometro nem participa da media de KM/L. A tela usa o recurso existente `frota`
e o destino individual `gestaofrota:relatorios`; nenhuma permissao nova e
concedida.

### `GET /api/frota_relatorio/consumo-rodagem`

Retorna o relatorio de consumo e rodagem por veiculo. Aceita os filtros
inclusivos `data_inicio=AAAA-MM-DD`, `data_fim=AAAA-MM-DD` e `veiculo_id`.
Quando o periodo e omitido, usa o primeiro dia do mes corrente ate hoje.
`formato=pdf` abre a mesma apuracao em PDF.

O relatorio inclui somente veiculos e abastecimentos de Diesel S500, Diesel S10
e ARLA; gasolina, etanol e veiculos flex ficam fora inclusive das opcoes do
filtro. Cada linha informa veiculo, KM total rodado, litros separados de S500,
S10 e ARLA, litros totais dos tres produtos e media geral ponderada de KM/L. O
cabecalho da tela e do PDF repete os totais gerais do conjunto filtrado.

A apuracao carrega o ultimo abastecimento diesel anterior ao inicio como base,
soma somente diferencas positivas de odometro e calcula `KM validos / litros de
S500 e S10 dos respectivos abastecimentos`. ARLA integra os litros totais, mas
nao avanca o odometro nem entra na media.

O dashboard de frota aplica a mesma regra ao historico completo e exibe, para
cada veiculo, `km_total_rodado` junto de `media_km`, que passa a representar a
media geral ponderada. O acesso permanece no recurso `frota` e no destino
individual `gestaofrota:relatorios`; nenhuma permissao e concedida
automaticamente.

### `GET /api/frota_relatorio`

Retorna o relatório solicitado em PDF inline por `tipo`.

Tipos suportados hoje:

- `resumo`
- `manutencoes`
- `trocas_oleo`
- `trocas_pneu`
- `abastecimentos`
- `abastecimentos_criticos`
- `lavagens`
- `historico_fretes`

O tipo `abastecimentos_criticos` usa os filtros opcionais `data_inicio` e
`data_fim` e cria três seções em folhas separadas, sempre agrupadas por posto,
com cabeçalho, logo da empresa, rodapé e paginação:

- placas similares;
- XML sem placa;
- KM incompatível.

## 10. Chat interno

### Endpoints

- `GET /api/chat/conversa`
- `GET /api/chat/mensagens/<id>/anexo`
- `POST /api/chat/mensagens`
- `PUT /api/chat/marcar_lidas`
- `GET /api/chat/unread`

### Modelo

O chat usa polling, nao WebSocket proprio.

Tabela principal:

- `chat_mensagens`

Campos:

- `remetente_id`
- `destinatario_id`
- `mensagem`
- `anexo_nome`
- `anexo_path`
- `anexo_mime`
- `anexo_tamanho`
- `lida`
- `data_envio`

Regras:

- `POST /api/chat/mensagens` aceita JSON simples ou `multipart/form-data` com campo `anexo`
- `GET /api/chat/conversa` ja devolve metadados de anexo e URLs de download/inline quando houver arquivo
- `GET /api/chat/mensagens/<id>/anexo` exige `usuario_id` e libera acesso apenas para remetente ou destinatario da mensagem

## 11. SIP, WebRTC e certificados

### 11.1 Endpoints de configuracao SIP

- `GET /api/sip/config`
- `PUT /api/sip/config`
- `POST /api/sip/freepbx/sync`
- `GET /api/sip/me`

### 11.2 `GET /api/sip/me`

Retorna:

- dados SIP do usuario
- configuracao SIP global ativa

Entrada:

- `X-Usuario-Id` no header
- ou `usuario_id` por query string

Regras:

- se header e query divergirem, retorna erro
- recusa usuario inexistente

### 11.3 `POST /api/sip/freepbx/sync`

Uso:

- sincronizar todos os usuarios ou um subconjunto no FreePBX

Payload exemplo:

```json
{
  "usuario_ids": [1, 2, 3],
  "convert_legacy": true
}
```

Retorno esperado:

- resumo de criados/atualizados/conflitos/pulados

### 11.4 Endpoints de certificados

- `GET /api/sip/cert.pem`
- `GET /api/sip/cert.crt`
- `GET /api/app/cert.pem`
- `GET /api/app/cert.crt`
- `GET /api/ca/cert.pem`
- `GET /api/ca/cert.crt`
- `GET /api/certs.p12`
- `GET /api/certs.pfx`
- `GET /api/sip/windows-install.ps1`
- `GET /api/sip/linux-install.sh`
- `GET /api/sip/apple.mobileconfig`

Observacao:

- quando a CA interna existe, o sistema privilegia entregar a CA como raiz de confianca

### 11.5 Estrutura SIP no banco

Tabela `usuarios`:

- `sip_habilitado`
- `sip_usuario`
- `sip_senha`
- `sip_ramal`

Tabela `sip_config`:

- `habilitado`
- `caller_id_template`
- `modo_ativo`
- `setevoip_config_json`
- `freepbx_config_json`

### 11.6 Regra funcional de permissao

- `sip_habilitado=0`
  - apenas chamadas internas entre ramais

- `sip_habilitado=1`
  - chamadas internas e externas

## 12. Comissao

### Endpoints

- `GET /api/comissao/lancamentos`
- `GET /api/comissao/lancamentos/exportar-xlsx`
- `POST /api/comissao/lancamentos`
- `DELETE /api/comissao/lancamentos/<id>`
- `GET /api/comissao/cadastros`
- `POST /api/comissao/cadastros`
- `DELETE /api/comissao/cadastros/<id>`
- `GET /api/comissao/cidades`
- `POST /api/comissao/cidades`
- `DELETE /api/comissao/cidades/<id>`
- `GET /api/comissao/relatorios`
- `GET /api/comissao/relatorios/pdf`

### Tabelas

- `comissao_lancamentos`
- `comissao_cadastros`
- `comissao_cidades`

### Observacao

O modulo concentra:

- percentuais por funcao
- lancamentos de movimento
- agregacao e emissao de PDF

## 13. Monitores proxied e portal de docs

Rotas:

- `/monitor/esxi/*`
- `/monitor/cameras/*`
- `/monitor/automacao/*`
- `/docs`
- `/docs/`
- `/docs/index.html`
- `/docs/documentacao.html`
- `/docs/diagramas.html`

Caracteristica:

- o backend principal nao replica toda a logica desses modulos
- ele atua como proxy para apps auxiliares iniciados sob demanda
- o monitor de automacao recebe leituras em `POST /monitor/automacao/api/leitura` e consulta a leitura mais recente em `GET /monitor/automacao/api/ultima`
- as telas de automacao incluem motores, historico, alarmes, tempo real e setores sob o mesmo prefixo
- o codigo externo do monitor e montado pelo caminho definido em `RB_AUTOMACAO_MONITOR_PATH`
- o portal `/docs` serve HTML estatico versionado, sem camada separada de build

## 14. Modelo de dados

### 14.1 Visao relacional resumida

```mermaid
erDiagram
    USUARIOS ||--o{ CHAT_MENSAGENS : envia
    USUARIOS ||--o{ CHAT_MENSAGENS : recebe
    MOTORISTAS ||--o{ FRETES : dirige
    VEICULOS ||--o{ FRETES : usado_em
    CARGAS ||--o{ FRETES : transporta
    FRETES ||--o{ DEVOLUCOES : gera
    VEICULOS ||--o{ DEVOLUCOES : associado
    CONFERENTES ||--o{ DEVOLUCOES : confere
    VEICULOS ||--o{ ABASTECIMENTOS : recebe
    VEICULOS ||--o{ MANUTENCOES : recebe
    VEICULOS ||--o{ TROCAS_OLEO : recebe
    VEICULOS ||--o{ TROCAS_PNEU : recebe
    VEICULOS ||--o{ LAVAGENS : recebe
    ESTOQUE_CONFERENCIAS ||--o{ ESTOQUE_CONFERENCIA_ITENS : contem
    ESTOQUE_PRODUTOS ||--o{ ESTOQUE_CONFERENCIA_ITENS : referencia
```

### 14.2 Tabelas principais e finalidade

### `usuarios`

Finalidade:

- identidade do usuario do sistema
- origem das credenciais SIP e do chat
- preferencia operacional de leitura CODBAR no modulo de estoque

Campos relevantes:

- `id`
- `nome`
- `login`
- `senha`
- `ativo`
- `data_cadastro`
- `codbar_modo`
- `sip_habilitado`
- `sip_usuario`
- `sip_senha`
- `sip_ramal`

Observacao importante:

- `senha` e hash do login do sistema
- `sip_senha` e mantida separadamente por exigencia da integracao SIP

### `veiculos`

Campos relevantes:

- `nome`
- `placa`
- `modelo`
- `km_atual`
- `intervalo_manut_km`
- `intervalo_oleo_km`

### `motoristas`, `conferentes`, `cargas`

Campos centrais:

- `id`
- `nome`
- `created_at`

Detalhe importante sobre `motoristas`:

- a tabela foi mantida por compatibilidade de API, mas agora representa colaboradores
- campos adicionais: `is_motorista`, `is_entregador`, `is_ajudante`
- `GET /api/motoristas` devolve esses papeis explicitamente para o frontend montar seletores e validacoes

### `fretes`

Campos relevantes:

- `nome`
- `motorista_id`
- `veiculo_id`
- `carga_id`
- `status`
- `observacao`
- `entregador_id`
- `km_atual`
- `peso`
- `qtd_entregas`
- `created_at`
- `updated_at`
- `finalizado_em`

Observacoes:

- `entregador_id` referencia a mesma tabela de colaboradores usada por `motorista_id`
- o frete finalizado continua persistido para historico e auditoria; a ocultacao visual do kanban acontece no frontend
- `GET /api/fretes` agora devolve tambem dados derivados da carga, incluindo `carga_veiculo_numero`, `carga_cidades` e totais de importacao, para a interface mostrar um rotulo consolidado do veiculo
- o dashboard de frota usa o ultimo frete por veiculo e exibe o nome consolidado com as cidades da carga quando disponivel

### `fretes_historico`

Usada para trilha operacional do kanban e dos eventos de frete:

- `frete_id`
- `acao`
- `status_anterior`
- `status_novo`
- `veiculo_nome`
- `motorista_nome`
- `entregador_nome`
- `usuario`
- `detalhes`
- `criado_em`

### `devolucoes`

Campos relevantes:

- `frete_id`
- `veiculo_id`
- `conferente_id`
- quantidades e observacoes de itens
- `fotos`

### `abastecimentos`

Campos relevantes:

- `veiculo_id`
- `km`
- `posto`
- `combustivel_tipo`
- `chave_acesso_nfe`
- `numero_nota`
- `emitente_nome`
- `valor`
- `quantidade_litros`
- `status`
- `data_liberacao`
- `data_abastecimento`

### `manutencoes`

- `veiculo_id`
- `tipo`
- `km`
- `valor`
- `data_registro`

### `trocas_oleo`

- `veiculo_id`
- `tipo`
- `km`
- `data_registro`

### `trocas_pneu`

- `veiculo_id`
- `data_troca`
- `km`
- `marca`
- `valor_total`
- `quantidade`
- `localizacao_posicao`
- `localizacao_lado`
- `localizacao`
- `observacao_rodizio`
- `data_registro`

### `lavagens`

- `veiculo_id`
- `data_lavagem`
- `km`
- `local`
- `valor`
- `observacao`
- `data_registro`

### `estoque_movimentos`

- `codigo_barras`
- `numero_nota`
- `nome_produto`
- `quantidade`
- `valor_unitario`
- `tipo_movimento`
- `origem_setor`
- `destino_setor`
- `referencia_tipo`
- `referencia_id`
- `usuario_registro`
- `data_registro`

### `estoque_produtos`

- `codigo_barras`
- `codigo_produto_nfe`
- `nome_produto`
- `unidade`
- `origem_cadastro`
- `criado_em`
- `atualizado_em`

### `estoque_produto_codigos`

- `produto_id`
- `origem_tipo` (`nfe_entrada`, `sellout`, `nfe_saida` ou `manual`)
- `codigo`
- `codigo_norm`
- `nome_origem`
- `ativo`
- a combinacao `origem_tipo + codigo_norm` e unica

### `vendas_orcamento_parametros`

- registro unico `id=1`
- `percentual_bonificacao`
- `percentual_terco`
- `preco_bonificacao`
- `preco_seco_retornavel`
- `preco_seco_pet`
- `atualizado_por`

### `vendas_orcamento_produtos`

- `produto_id`, ligado a `estoque_produtos`
- `categoria`: `RETORNAVEL`, `PET_2L`, `PET_600ML` ou `PET_200ML`
- `preco_unitario`
- `ordem`
- `ativo`

### `vendas_orcamentos` e `vendas_orcamento_itens`

- cabecalho do cliente, cidade, data, observacao e identidade do vendedor
- copia dos cinco parametros usados na emissao
- quantidades e valores consolidados da memoria de calculo
- itens com copia do nome, categoria, unidade, quantidade, preco e total da linha
- o numero exibido e derivado como `ORC-AAAA-000000`
- a edicao preserva o numero e o vendedor original, substitui os itens e recalcula os totais com a configuracao vigente

### `estoque_conferencias`

- `numero_nota`
- `chave_acesso`
- `serie`
- `emitente_nome`
- `emitente_cnpj`
- `destinatario_nome`
- `destinatario_cnpj`
- `data_emissao`
- `status`
- `origem_setor`
- `destino_setor`
- `arquivo_origem`
- `recebido_por`
- `confirmado_em`

### `estoque_conferencia_itens`

- `conferencia_id`
- `item_seq`
- `produto_id`
- `codigo_produto_nfe`
- `codigo_barras`
- `nome_produto`
- `unidade`
- `quantidade_nfe`
- `quantidade_conferida`
- `valor_unitario`
- `estoque_movimento_id`
- `consolidado_em`

### `logs_exclusoes`

Usada para trilha minima de auditoria:

- `usuario`
- `entidade`
- `item_id`
- `descricao`
- `data_evento`

### `chat_mensagens`

- `remetente_id`
- `destinatario_id`
- `mensagem`
- `anexo_nome`
- `anexo_path`
- `anexo_mime`
- `anexo_tamanho`
- `lida`
- `data_envio`

### `sip_config`

Guarda a configuracao global do cliente SIP:

- perfil ativo
- templates
- configuracoes serializadas em JSON

### `nfe_config`

Guarda o modo de integracao da NF-e e regras de duplicidade:

- `habilitado`
- `modo_ativo`
- `consulta_url`
- `abrir_portal_ao_bipar`
- `bloquear_notas_duplicadas`
- `destinatario_cnpj`
- `certificado_arquivo`
- `certificado_senha`
- `updated_at`

### `comissao_lancamentos`

Tabela mais densa do dominio de comissao, com:

- valores por linha de negocio
- taxas
- percentuais
- `total_pedidos`, interpretado nos relatorios como quantidade de entregas
- dados de rota, vendedor, motorista, entregador e usina; o motorista e
  preservado na criacao, edicao e exportacao de contingencia

O ranking de devolucoes classifica cada frete pelo seu `total_pedidos`: `ate_5`
ou `acima_5` entregas. Os resultados de cada entregador sao acumulados
separadamente por faixa, portanto o mesmo entregador pode aparecer nas duas. Em
cada faixa, ordena pelo menor percentual de devolucao e usa o maior volume
carregado como desempate.

A exportacao XLSX gera a aba `Cargas Lançar` com as colunas A-AF no mesmo
padrao da planilha de contingencia de comissoes.

### `comissao_cadastros`

Cadastro base por funcao:

- `codigo`
- `nome`
- `funcao`
- percentuais
- `ativo`

### `comissao_cidades`

Cadastro simples de rotas/cidades usado no modulo de comissao.

## 15. Inicializacao de schema

O schema nasce em duas camadas:

- `sql/init_riobranco.sql`
  - base de criacao inicial

- `ensure_schema()` em `server.py`
  - corrige colunas faltantes
  - cria tabelas adicionadas depois
  - executa ajustes incrementais

Isso significa que o banco em producao evolui no startup do backend.

## 16. Persistencia fora do banco

Itens salvos em disco:

- fotos de devolucao
- anexos do chat
- PDFs de abastecimento
- backups SQL
- certificados e CA
- SQLite e HLS das cameras no volume `cameras_data`
- SQLite do monitor de automacao em `app_data/automacao/homologacao.db`
- XMLs e snapshots importados manualmente em `sync-import/`

Na importacao automatica de e-mails, anexos `.xml` e `.zip` pendentes no disco
sao varridos antes da consulta POP3. Remessas de remetentes configurados em
`RB_EMAIL_XML_TRUSTED_SENDERS` usam o limite ampliado de
`RB_EMAIL_XML_TRUSTED_ZIP_MAX_ENTRIES`, mantendo os limites por arquivo e por
tamanho total do ZIP.

## 17. Observacoes importantes para integradores

- o sistema nao expone um token JWT formal
- a autenticacao do frontend e simples e centrada em sessao local
- chamadas sensiveis dependem de coerencia entre o cliente e os headers enviados
- para SIP, o navegador nao deve usar diretamente a senha do sistema
- o modo SIP mais importante hoje e `freepbx`
- importacoes NF-e devem usar o XML oficial; a consulta publica com reCAPTCHA e apenas suporte operacional
- o portal `/docs` e servido pelo mesmo backend e faz parte da superficie exposta da aplicacao
- a ausencia de RBAC fino exige cuidado redobrado com quem opera funcoes como exclusao, sync SIP e importacao XML

## 18. Resumo

Do ponto de vista de API e dados, o sistema e um monolito com:

- rotas especializadas por dominio
- algumas rotas CRUD genericas para tabelas simples
- dados centrais em MariaDB
- arquivos auxiliares em disco
- fluxos integrados de estoque/NF-e, chat com anexo e relatorios PDF de frota
- integracao forte com FreePBX, Nginx e bootstrap de certificados

## Menu: contagem, orcamentos e e-mails (10/09/2026)

- `GET /api/vendas/orcamentos/relatorio`: filtros opcionais `inicio`/`fim` (ISO), `q` (cliente, cidade ou vendedor) e `pagina`. Retorna `orcamentos`, `total`, `valor_real` agregado do filtro, `pagina` e `limite=50`. Le somente `vendas_orcamentos`; preserva valores emitidos. Recurso `vendas_orcamentos_relatorio`; tambem permite GET do PDF individual.
- Contagem consulta `GET /api/estoque/produtos` e `/api/estoque/posicao` com recurso `estoque_contagem`. Rascunho na pagina e CSV permanecem; em 11/09/2026 foi adicionada finalizacao com ajuste e historico sob o recurso separado `estoque_contagem_finalizar`. Relatorio usa `estoque_contagem_relatorio`; detalhes em `CONTAGEM_ESTOQUE.md`. Acerto mantem sua autorizacao administrativa.
- Gestor de e-mails: `GET /gestor-emails/historico`, `/recuperar`, `/backup` apresentam as acoes separadamente. Os POST existentes `/importar-historico-xml` e `/recuperar-conteudo` continuam sob `riob-email:operacao` (ou `*`).
- `POST /gestor-emails/backup/download`: recurso `riob-email:backup` (ou `*`), ZIP dos registros importados e anexos disponiveis; metadados JSONL por lote de 100, sem credenciais/configuracoes, sem acesso aos servidores de e-mail. Exige acesso ao modulo e retorna `Cache-Control: no-store`. Anexos fora da raiz permitida ou ausentes sao marcados indisponiveis.

### Leitura do SELLOUT diario (20/10/2026)

`POST /api/vendas/diario/importar` sem upload le exclusivamente
`SELLOUT_D.CSV` de `IND3/AnalyticsCTA/Dados` e `INDB/AnalyticsCTA/Dados`, sem
restricao de horario e com recurso `vendas` no proxy. As fontes sao validadas e
unificadas antes da transacao. Uma fonte com cabecalho valido e zero registros
nao bloqueia a outra; somente as duas fontes sem registros, um cabecalho
invalido ou uma linha invalida impedem a carga. Linhas novas sao acumuladas sem apagar outras
linhas da mesma competencia; duplicatas identicas ja existentes ou repetidas
entre origens ficam pendentes para decisao do operador. O bloco
`sellout_diario` retorna `status`, fontes, linhas, `linhas_importadas` e
`duplicadas_pendentes`. Upload
TXT retorna `400`; carga PDF e correcao TXT/PDF retornam `410`.
A leitura automatica ocorre as 08:00, no fuso America/Sao_Paulo; detalhes em
[SELLOUT_AUTOMATICO.md](SELLOUT_AUTOMATICO.md).

Se o lock ja estiver ocupado, o POST retorna `202`, `processando=true` e
`manual_agendada=true`. Uma fila unica repete automaticamente a leitura completa
assim que a execucao atual terminar. `GET /api/vendas/diario/status-leitura`
retorna os metadados leves usados pela tela durante esse acompanhamento.

`GET /api/vendas/diario` e a resposta da leitura conjunta incluem
`ultima_leitura`. O objeto guarda `origem`, `atualizado_em`, `em_andamento` e
um mapa `fontes` para SELLOUT_D IND3 e SELLOUT_D INDB. Cada fonte informa
estado, horario da tentativa, caminho, quantidades e mensagem. O resultado
persiste no volume de dados e continua visivel depois de atualizar a pagina ou
reiniciar o container. A rota e o quadro mantem o recurso existente `vendas`.
`GET /api/vendas/diario`, o dashboard diario e os relatorios por periodo leem
as linhas dessa base unificada. O identificador continuo existente e mantido
para preservar as competencias historicas, mas sua origem ativa passa a ser
`source_type=sellout_diario_auto`. Periodos presentes no arquivo diario sao
acumulados atomicamente; periodos historicos ausentes permanecem intactos.

`GET /api/vendas/diario/importacoes` lista o historico recente, ate 100
pendencias, o total por tipo e a quantidade classificada como duplicidade. Cada
carga inclui `periodo_datas`, o intervalo real das linhas importadas ou pendentes
(por exemplo, `1-5/12/26`); sem datas reais, a interface usa `competencias`.
`POST /api/vendas/diario/importacoes/pendencias/<id>/decidir` aceita `confirmar`
para incluir o registro ou `rejeitar` para descarta-lo. A rota
`POST /api/vendas/diario/importacoes/pendencias/rejeitar-duplicados` rejeita em
uma transacao somente as pendencias `duplicada_base` e
`duplicada_entre_fontes`; outros motivos continuam exigindo decisao individual.
As decisoes, usuario e horario permanecem auditaveis nas tabelas
`vendas_sellout_importacoes` e `vendas_sellout_pendencias`. As rotas reutilizam
o recurso `vendas` e o bloqueio individual de
`workflow:vendas_diario_importar`, sem novas concessoes.

## Custo do produto

`GET /api/custo-produto` lista produtos AGUA/PET/GFA ativos e suas estimativas;
`PUT /api/custo-produto/<produto_id>` salva formula com volume da garrafa,
unidades por pacote, itens de apresentacao por uma garrafa pronta,
quantidade/valor por litro de agua quente e revisao. Recurso `custo_produto`; tabela
`custo_produto_formulas`. Contrato e calculo em [CUSTO_PRODUTO.md](CUSTO_PRODUTO.md).
`DELETE /api/custo-produto/<produto_id>` recebe a `revisao` atual, remove somente
a formula e preserva cadastro do produto, estoque e referencias fiscais. O produto
volta a ficar disponivel para cadastrar ou autocompletar uma formula no futuro.
`DELETE /api/custo-produto/produtos/<produto_id>` retira um produto somente da
lista e do dashboard de custo de producao; `POST
/api/custo-produto/produtos/<produto_id>/restaurar` o inclui novamente. Ambos
preservam cadastro de estoque, saldo, formula e referencias NF-e/SPED e usam o
recurso `custo_produto`.

A base usa `PUT /api/custo-produto/xarope` (rendimento e ingredientes). Xaropes
compostos por sabor usam `POST /api/custo-produto/xaropes-compostos` e `PUT
/api/custo-produto/xaropes-compostos/<id>`, com litros de base, rendimento e
itens do sabor. O rendimento significa litros de bebida pronta produzidos pelo
lote; o custo por 1000 L e `custo_lote * 1000 / rendimento`. Cada produto informa
`xarope_composto_id` e revisao; o volume da embalagem recebe a parcela proporcional
do custo por 1000 L. `dose_litros_1000` permanece apenas como compatibilidade e
e derivado em `xarope_base_litros_1000`; nao e entrada manual. O GET inclui `insumos`, `xarope` e `xaropes_compostos`. O recurso
permanece `custo_produto` em todas essas operacoes. `GET/PUT
/api/custo-produto/rateio` usa o mesmo recurso para configurar mao de obra,
impostos, energia, caldeira/lenha, agua e outros por valor mensal, R$/h, R$/L
ou percentual do custo direto. Valores por hora sao divididos pela
`capacidade_litros_hora`; os dados ficam em `custo_produto_rateio` com revisao
otimista.

Precos sao calculados pela ultima NF-e de fornecedor importada, ate hoje,
com origem exposta na resposta. Itens aceitam `fator_compra`, `unidade_compra`
e `preco_provisorio`. O provisorio e usado somente quando nao ha NF-e utilizavel;
a NF-e passa a ter prioridade automaticamente. `preco_unitario` enviado e ignorado.
No SPED, os vinculos confirmados pelo XML continuam prioritarios; sem eles, a
descricao C170 e comparada ao `estoque_produtos.descricao_sped` cadastrado pelo
operador, com igualdade apos normalizar caixa, acentos e espacos. O campo deve
ser unico entre produtos ativos. Nome aproximado e assinaturas de embalagem
permanecem apenas como contingencia para cadastros antigos sem a amarracao.
Em itens de peca, `ML` no XML e interpretado como milheiro quando a descricao
e os codigos SPED `28`/`68`/`429` confirmados no `0190` tambem equivalem a milheiro;
o codigo historico `22` equivale a saco. Um nome tecnico manual distintivo pode
identificar uma descricao C170 maior quando o resultado e unico. Rotulos
truncados usam sabor e passo (`33,5`/`23`/`16,6` cm), e preformas usam cor e
faixa de peso, sempre exigindo uma unica correspondencia. O SPED nao informa a
capacidade de um saco: nesse caso `fator_compra` continua obrigatorio.
Rotulo, tampa e preforma exigem que a descricao fiscal seja do mesmo tipo de
embalagem, evitando vinculo com a bebida pronta de nome semelhante. A descricao
identifica tampa, rotulo, preforma, garrafa ou rolha. Vinculos confirmados em
XML de entrada continuam definindo a identidade do fornecedor. A capacidade
cadastrada converte, por exemplo, uma caixa de preformas em custo por unidade.
AGUA nao exige xarope; PET/GFA exigem composto. O calculo retorna custos sem
rateio e com rateio por 1000 L, litro, unidade e pacote. PET/garrafa, tampa,
rotulo e demais itens de apresentacao usam quantidade por garrafa; o servidor
os converte para 1000 L com `1000000 / volume_ml` e retorna em `itens_unidade`
os custos por garrafa, pacote e 1.000 L. O rateio aceita `combustivel` com tipo
`mensal_horas`, dividido por `horas_semanais * 52 / 12` (44 por padrao) e pela
capacidade em L/h. O tipo `abastecimentos` soma automaticamente todos os
abastecimentos concluidos do mes mais recente com dados e divide o valor pelo
volume mensal de producao, expondo periodo, registros e litros da origem. Os sabores retornam o custo dos ingredientes sem base e do
composto com base por litro de bebida pronta.
`GET /api/custo-produto/dashboard` usa `custo_produto_dashboard`, independente
da edicao. Retorna `xarope_base`, `sabores`, `rateio` e somente produtos com
formula de producao. A tela organiza cards de Agua, PET e Retornavel por sabor
e exibe custo sem/com rateio por unidade e pacote, com a formula, o rateio e a
ultima compra disponivel ate hoje, alem do custo individual da tampa,
PET/garrafa, rotulo e demais itens por garrafa, pacote e 1.000 L. Nao
retorna apuracao diaria nem serie mensal.
RELATORIOS > RioB > Custo produto tambem consome esse mesmo endpoint e snapshot.
Para isso, `xarope_base`, `sabores` e `produtos` incluem seus itens ja
precificados, com fonte, compra, nota, unidade, conversao e `custo_formula`.
A tela abre uma folha por sabor com a memoria de rateios, xaropes, componentes,
embalagens e totais em 1.000 L/litro/unidade/pacote; nao cria uma segunda regra
de calculo e usa a mesma permissao `custo_produto_dashboard`.
Sem compra/conversao valida nem valor provisorio, custos ficam pendentes. Ver regras de vinculo,
conversoes, datas e permissoes em [CUSTO_PRODUTO.md](CUSTO_PRODUTO.md).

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
diaria permanece separada.
Gastos compartilhados sao rateados pelos litros. Desperdicio vem exclusivamente
das faltas em contagens finalizadas, agrupadas por setor/grupo de estoque;
perdas especificas de producao ficam para uma etapa futura. As APIs
`/api/custo-diario` (GET/PUT) e `/api/custo-diario/dashboard` (GET) validam sessao,
recursos e bloqueios individuais; nao concedem acesso nem movimentam estoque.
Regras, snapshots e limites em `apps/riob/source/docs/CUSTO_DIARIO.md` na raiz.

### Carteira total de PDVs (03/10/2026)

Dados > RioB > Totais de PDVs por vendedor importa PDF de Cobertura com
conferencia. GET/POST `/api/vendas/pdvs-totais` e POST `/conferir` usam o
recurso proprio `vendas_pdvs`; os relatorios conservam `vendas`. O percentual
das faixas usa a carteira total atual, independente do periodo/grupos/PDV,
com pendencia quando falta denominador. PDF, usuario e alteracoes permanecem
no historico transacional. Ver [regras, API e testes](PDVS_POR_VENDEDOR.md).

Em 05/10/2026, o resumo do mix distingue `total_carteira_importada` (soma
conhecida, visivel mesmo parcial) de `total_carteira` (denominador completo).
Pendencias nao ocultam o que ja foi importado; percentuais de um conjunto
incompleto permanecem nulos. Vendedor com carteira conserva seu percentual.

### preço med.varia (07/10/2026)

`GET /api/vendas/relatorio` aceita `visao=precos_cidade` nos tipos canonicos
`variacao_preco` e `preco_medio`. Resumo: cidade/produto/grupo com numero de
PDVs, itens e min/max (somente variacao). Detalhe: `detalhe=1`, `cidade`,
`produto` e `grupo` obrigatorios, preservando vendedor/datas. Retorna PDVs e
media ponderada somente no tipo autorizado. Datas ausentes resolvem o ultimo
mes disponivel e retornam limites explicitos; um limite isolado e preservado.

O frontend mostra totais ao lado do submenu e filtros abaixo, sem mes nem
periodo duplicado. PDVs, media e ordenacao por nome/valor ficam no popup.
O cache inclui todos os filtros e a visao/detalhe. SQL parametrizado, sem
amostragem de PDVs, preserva exclusao de Balcao/Outros e bonificacoes.
Min/max excluem devolucoes; medias usam valor/quantidade liquidos dos PDVs
incluidos na linha. Veja criterios e casos limites em
[Precos por cidade e ordenacao](ORDENACAO_PRECOS.md).

As duas escolhas individuais de Usuarios e acessos continuam independentes
sob `riob:vendas`. O proxy discrimina tipo/alias; `origem=dashboard` so vale
para a visao antiga do dashboard. A nova visao nunca emite valores do tipo
nao autorizado. APIs antigas sem visao, PDF e dashboard mantem seus contratos.
Sem concessoes automaticas, alteracoes de banco ou sincronizacao de dados.

### Ranking anual e relacao vendedor/cliente (08/10/2026)

O tipo percentual_vendas_anual aceita visao=anual_clientes: retorna ranking
por vendedor quando Todos, por cliente quando ha vendedor, com diferenca de
volume em hl. detalhe=1 e pagina adicionam vendas paginadas da entidade com
os mesmos filtros. A lista clientes_disponiveis passa a respeitar vendedor,
inclusive com opcoes em cache; referencia e vendedores permanecem globais.
Preserva as regras anuais de arredondamento, ano parcial e intervalo inclusivo.
O servidor exige a escolha individual do relatorio; dashboard envia origem
propria, sem liberar ranking/detalhes. Contratos antigos permanecem compativeis,
sem concessao automatica ou operacao de banco persistente. Ver
[Vendas anual: ranking e popup](VENDAS_ANUAL_RANKING.md).

### Importacao TXT/CSV/ODS de manutencao (09/10/2026)

`POST /api/manutencoes/importacoes-txt/preview` recebe ate 20 arquivos TXT/CSV/ODS
multipart, interpreta cabecalhos conhecidos ou quatro/cinco colunas posicionais
e, no ODS, o padrao `LOCAL`, `TIPO/AGRUPADO`, `VEICULO`, `DIA`, `MES`, `DESC`,
`VALOR`, `ID` e `ANO` opcional. Retorna notas agrupadas sem expor o texto bruto. `POST
/api/manutencoes/importacoes-txt` rele os mesmos arquivos, aplica somente os
ajustes permitidos de fornecedor, veiculo e selecao e grava a fila de
conferencia. Ambos exigem `gestaofrota:manutencao` (`frota`).

Entradas usam chave idempotente; confirmadas nao reabrem. A fila
`manutencao_xml_pre_lancamentos` distingue `origem_tipo=txt` ou `ods`, preserva arquivo,
linhas originais e alertas. A confirmacao em `POST /api/manutencoes` copia essa
origem para o historico. Formatos, limites e casos ambiguos estao em
[Importacao TXT/CSV/ODS de manutencao](IMPORTACAO_TXT_MANUTENCAO.md).
