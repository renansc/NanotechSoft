# SELLOUT diario automatico

## Regra vigente desde 20/10/2026

Vendas Diario e os relatorios de vendas usam somente `SELLOUT_D.CSV` das bases
IND3 e INDB. O arquivo possui `Data` real e contem as informacoes necessarias
para consultas diarias, mensais e anuais. `SELLOUT_M.CSV`, TXT de pedidos e PDF
de carga nao participam mais da importacao nem aparecem na interface.

As fontes atuais sao:

- `/imports/sellout/IND3/SELLOUT_D.CSV`;
- `/imports/sellout/INDB/SELLOUT_D.CSV`.

A leitura conjunta valida cabecalho, competencia e data de cada linha e grava
tudo em uma transacao. As linhas novas sao acumuladas na competencia, portanto
uma carga da segunda quinzena nao apaga a primeira e duas bases podem entregar
recortes diferentes do mesmo mes. Uma origem pode conter somente o cabecalho
quando legitimamente nao houver vendas nela; nesse caso, a outra origem valida
e processada normalmente. A carga e bloqueada se as duas origens estiverem sem
registros, se faltar o cabecalho ou se uma linha existente for invalida.
Coincidencias exatas com a base existente ou
entre IND3 e INDB nao sao descartadas nem somadas silenciosamente: ficam em
**Importacoes e conferencia** para o operador confirmar a segunda ocorrencia ou
rejeita-la. A base continua usa o identificador historico
`sellout-mensal-continuo` apenas por compatibilidade, com
`source_type=sellout_diario_auto`.

Cada leitura fica registrada em `vendas_sellout_importacoes`. As duplicidades
ficam em `vendas_sellout_pendencias`, com origem, linha, resumo e decisao; as
linhas efetivamente aceitas mantem o lote e uma assinatura exata em
`vendas_relatorio_itens`. Na primeira leitura apos a atualizacao, assinaturas de
linhas historicas da competencia sao preenchidas dentro da mesma transacao para
que o conteudo ja existente tambem participe da conferencia. Confirmar inclui
uma segunda ocorrencia; rejeitar preserva somente a ocorrencia anterior. A
repeticao do mesmo conjunto de arquivos continua idempotente pela assinatura da
carga.

O botao **Rejeitar duplicados** decide em uma unica transacao somente as
pendencias classificadas como `duplicada_base` ou `duplicada_entre_fontes`. Ele
mostra a quantidade e permanece desabilitado quando nao ha duplicidades. Uma
pendencia de qualquer outro tipo nunca entra nessa acao coletiva: continua na
lista para o operador conferir e escolher **Confirmar** ou **Rejeitar**
individualmente.

O exportador pode omitir colunas opcionais vazias no final de uma linha, como
`Ajudante2`. O leitor completa esse sufixo com valores vazios. Campos
obrigatorios ausentes, lacunas no meio da linha e colunas extras continuam
invalidando a fonte inteira; a mensagem identifica IND3 ou INDB e a base
anterior permanece ativa.

O botao **Atualizar pelo SELLOUT diario** executa a leitura imediatamente. O
agendador das 08:00 e o monitor da janela operacional observam somente os dois
arquivos `_D`. Upload TXT retorna 400; carga PDF e correcao TXT/PDF retornam 410.
No Compose, `RB_SELLOUT_D_AUTO=1` habilita a rotina;
`RB_SELLOUT_D_HOST_DIR_IND3` e `RB_SELLOUT_D_HOST_DIR_INDB` definem as pastas do
host, e `RB_SELLOUT_D_ARQUIVOS` informa os dois caminhos dentro do container.
Fora do Compose, `RB_SELLOUT_D_ARQUIVO` permanece disponivel para uma fonte
unica. Nomes de ambiente `_M` nao controlam mais a rotina vigente.
O restante deste documento descreve a evolucao historica da carga mensal e nao
deve ser usado como regra operacional atual.

## Historico anterior: SELLOUT mensal

O RioB consulta e unifica estas duas fontes em cada leitura:

- `smb://192.168.200.121/d/IND3/AnalyticsCTA/Dados/SELLOUT_M.CSV`;
- `smb://192.168.200.121/d/INDB/AnalyticsCTA/Dados/SELLOUT_M.CSV`.

Os compartilhamentos CIFS ja estao montados no host em `/media/serverwin`. O
Compose expoe somente as duas pastas Dados, separadamente e em modo somente
leitura, sob `/imports/sellout/IND3` e `/imports/sellout/INDB`. Credenciais SMB
permanecem na montagem do host, fora do codigo.

O arquivo verificado em setembro de 2026 possui 7.735 linhas, `Mes&Ano=09/2026`
e campos Data, Data Pedido, Data NFe e Numero nf vazios. Trata-se de consolidado
mensal, nao de lancamentos individuais. A rotina valida Mes&Ano de todas as
linhas antes de escrever. O primeiro dia do mes em `data_ref` representa somente
a competencia; `data_texto` registra `MM/AAAA (mensal)`. Essa fonte nao confirma
cards diarios nem permite relatorios de volume por dia.

## Operacao historica anterior a 20/10/2026

- `RB_SELLOUT_M_AUTO=1` habilita a rotina no Compose local do RioB.
- `RB_SELLOUT_M_HOST_DIR_IND3` e `RB_SELLOUT_M_HOST_DIR_INDB` definem as duas
  pastas montadas no host.
- A leitura automatica acontece uma vez por dia, as 08:00 no fuso
  `America/Sao_Paulo`. `RB_SELLOUT_M_INTERVALO_MINUTOS` deixou de ser utilizado.
- Fora do Compose, `RB_SELLOUT_M_ARQUIVOS` recebe os caminhos separados por
  `:` no Linux. `RB_SELLOUT_M_ARQUIVO` continua aceito para uma instalacao
  antiga com fonte unica.
- O startup apenas agenda a proxima ocorrencia das 08:00; nao importa o
  arquivo ao subir o app. Se o app iniciar depois desse horario, aguarda o dia
  seguinte. A rotina independe de navegador aberto e nao inicia no Render.
- O botao **Ler pastas automaticamente** le TXT, PDF e tambem o SELLOUT mensal
  imediatamente, em qualquer horario. Essa leitura nao muda o agendamento das
  08:00. Falhas de SELLOUT nao impedem a leitura dos TXT/PDF, e a resposta mostra
  atualizado, sem alteracoes, desabilitado, em processamento ou erro.
- Se outra varredura TXT/PDF estiver ativa quando o operador usar o botao, a
  leitura completa fica em uma fila unica. Ao liberar o lock, ela executa TXT,
  PDF, IND3 e INDB automaticamente; o pedido manual nao e mais descartado.
- A varredura periodica existente de TXT/PDF continua sem ler o SELLOUT mensal.
  O botao nao depende de `RB_SELLOUT_M_AUTO`, que controla somente o agendador;
  a habilitacao de Vendas e as permissoes do usuario continuam obrigatorias.
- Em caso de falha as 08:00, a proxima tentativa automatica ocorre no dia seguinte;
  o operador pode tentar antes pelo botao. O arquivo continua exigindo 60 segundos
  de estabilidade, inclusive na leitura manual.
- Os dois arquivos precisam existir e estar sem modificacao ha pelo menos 60
  segundos. Tamanho e mtime de ambos sao conferidos novamente depois das copias
  temporarias. Se qualquer fonte estiver ausente, invalida ou mudar durante a
  leitura, nenhuma competencia e substituida e a base anterior e preservada.
  Os temporarios sao removidos ao terminar, inclusive em caso de falha.

Os dados usam as tabelas existentes `vendas_relatorios_importados` e
`vendas_relatorio_itens`, com um unico identificador `sellout-mensal-continuo`.
Uma assinatura SHA-256 conjunta dos dois conteudos e das regras evita reimportar
o mesmo conjunto, mesmo quando a data de modificacao muda. Um lock MySQL impede
duas gravacoes simultaneas por processos diferentes.

Cada CSV e validado antes da uniao e os cabecalhos devem ser iguais. As linhas
das duas bases sao concatenadas, inclusive quando o mesmo vendedor aparece em
ambas. Uma linha integralmente identica em fontes diferentes e mantida apenas
uma vez; repeticoes dentro do mesmo CSV sao preservadas porque podem representar
vendas legitimas. Em 09/10/2026, IND3 continha 201 linhas e INDB 929, sem
duplicatas cruzadas: a uniao validada tinha 1.130 linhas. O vendedor
`020-ALEX SANDER` aparecia nas duas fontes, com 251 linhas somadas.

Quando qualquer arquivo muda, os meses presentes na uniao sao substituidos integralmente em
uma transacao junto com seus metadados. Isso atualiza valores consolidados,
novos clientes/produtos e correcoes sem somar duas vezes o acumulado mensal.
Meses ausentes sao preservados. Falha de leitura, competencia invalida, ambas
as fontes vazias ou falha SQL mantem a base anterior, geram log e permitem nova tentativa manual ou no proximo dia.
Pressuposto: as duas fontes juntas formam o consolidado completo de cada mes presente.
O produtor deve preferir publicar o CSV por troca atomica, pois nenhuma checagem
de mtime pode provar a completude de um exportador pausado por longo periodo.

Depois do commit, a base continua e selecionada automaticamente para os
relatorios. Projecoes de vendas dessa base consultam o banco sem exigir
"Processar relatorios" e sem acumular novos arquivos JSON. Projecoes em memoria
reutilizam o cache curto existente, identificado pela assinatura transacional
do conteudo para invalidacao entre processos. O historico de
estoque possui TTL preexistente de ate cinco minutos.

## Carga inicial do historico

A carga inicial e uma operacao explicita de dados em
`POST /api/vendas/sellout/historico`, independente do startup, agendador e deploy.
Aceita exatamente uma origem por requisicao:

- `{"arquivo": "VENDAS/2SELLOUT_D.CSV"}`: CSV relativo a pasta Relatorios.
- `{"import_id": "ID_DA_IMPORTACAO_ANTIGA"}`: arquivo original de uma importacao
  registrada anteriormente. Os registros antigos permanecem intactos.

A base continua deve existir antes dessa carga. O arquivo completo e validado
antes das gravacoes e separado em arquivos temporarios por competencia para
limitar memoria. Cada mes ausente e inserido em uma transacao, mantendo os
meses existentes (inclusive o mes corrente), mesmo se o historico se sobrepoe.
Repetir uma carga nao soma nem sobrescreve meses ja presentes. Se houver uma
falha entre meses, a resposta lista os concluidos e a repeticao retoma somente
os faltantes. Cada mes incluido registra origem, assinatura e quantidade em
`vendas_sellout_historico`, na mesma transacao dos itens.

Datas reais do campo Data sao mantidas quando pertencem a Mes&Ano. Linhas sem
data continuam marcadas como mensais. A assinatura do arquivo monitorado fica
intacta: acrescentar historico nao exige reimportar o mes corrente. As projecoes
consideram tambem quantidade acumulada e updated_at para invalidar os resultados
anteriores a carga inicial. Os arquivos temporarios sao removidos ao terminar.

O arquivo historico local `VENDAS/2SELLOUT_D.CSV` cobre junho a dezembro de 2025
e janeiro a marco de 2026. O upload `20260903_154559_SELLOUT_M.CSV` cobre agosto
2026. Janeiro a maio de 2025 e abril a julho de 2026 nao constam nessas fontes;
nao preencher esses periodos com zeros nem inferir seus valores.

Depois da carga inicial, a rotina diaria das 08:00 segue substituindo apenas as
competencias presentes no SELLOUT_M, preservando os demais meses do historico.

## Verificacao

`PYTHONPATH=apps/riob/source python3 -m unittest discover -s apps/riob/source/tests -p test_sellout_auto.py -v`

Na aplicacao, `Import / Importar SELLOUT` lista as cargas, quantidades importadas
e duplicidades pendentes/confirmadas/rejeitadas. `Config > Vendas` continua
listando a base continua, quantidade acumulada e ultima atualizacao. Os logs de
`riob-app` registram falhas de leitura/importacao. Subir o
codigo usa exclusivamente `./up.sh`; publicar codigo usa os comandos da raiz.

## Consulta e interface

Com a base continua ativa, Config > Vendas apresenta somente essa base. As
importacoes anteriores permanecem no banco para auditoria e carga historica,
sem opcoes de alternancia, exclusao ou processamento de caches no fluxo
automatico. `GET /api/vendas/meses` lista as competencias diretamente do indice
do banco antes de carregar indicadores. Relatorio e dashboard possuem seletor
de mes. O resumo de bonificacoes le somente o mes escolhido, evitando
materializar todo o historico para abrir uma tela mensal.

Na tela Importar SELLOUT, abaixo do botao **Ler pastas automaticamente**, o
quadro **Ultima leitura das pastas** permanece visivel depois de recarregar a
pagina. Ele mostra separadamente TXT, PDF, SELLOUT IND3 e SELLOUT INDB, com
data/hora, estado, arquivos, linhas e erros. Os estados possiveis incluem
sucesso, sem alteracoes, sem arquivos, parcial, erro, em andamento,
interrompido, desabilitado e nunca executado. Uma execucao marca imediatamente
as fontes como em andamento; se o processo terminar sem concluir, elas passam a
interrompido. A tentativa manual atualiza as quatro fontes;
o agendador de TXT/PDF e o SELLOUT das 08:00 atualizam apenas suas fontes.
O ultimo resultado fica em `RB_DATA_DIR/vendas-diario-ultima-leitura.json`, no
volume persistente do RioB. Esse arquivo contem somente metadados operacionais,
sem conteudo dos relatorios.

TXT e PDF funcionam como pastas de entrada. Com
`RB_VENDAS_DIARIO_LIMPAR_PROCESSADOS=1`, o Compose monta essas duas pastas para
escrita e remove o arquivo somente depois de todas as cargas nele terem sido
importadas, reativadas ou reconhecidas como ja importadas/sem vendas. Arquivos
com erro de leitura, erro em qualquer pagina ou falha de importacao permanecem
na origem para correcao e nova tentativa. A remocao valida que o arquivo esta
dentro da pasta configurada. As duas fontes SELLOUT continuam montadas em modo
somente leitura e nunca entram nessa limpeza.

Quando ha falha TXT/PDF, **Arquivos com erro** mostra nome, pagina e mensagem.
**Tentar novamente** reprocessa o arquivo preservado; para PDF, **Corrigir
vendedor** permite selecionar o responsavel antes da reimportacao. O TXT aceita
o relatorio Pocket PC/WCE alem de Conferencia de Pedidos. No PDF, paginas sem
novo numero de mapa sao anexadas a carga anterior. O processamento permanece
idempotente: uma carga ativa do mesmo vendedor e reconhecida como ja importada,
mesmo ligada a frete; vendedor diferente gera conflito e nao altera o vinculo.

## Acessos da leitura manual

`POST /api/vendas/diario/importar` sem arquivo multipart aciona a leitura conjunta
com `incluir_sellout=True`. O retorno `sellout` inclui `fontes`, `linhas_mes` e
`duplicadas_ignoradas`; `ultima_leitura` traz o quadro persistido por fonte.
`GET /api/vendas/diario` tambem retorna `ultima_leitura`, incluindo
`em_andamento`, para reconstruir o quadro ao abrir a tela. O envio de TXT
individual continua importando somente
esse TXT. O recurso existente `riob:vendas` e mantido nos manifests e no servidor;
o catalogo em Configurar > Usuarios e acessos o identifica como
`Vendas e importacoes (TXT, PDF e SELLOUT)`. Nenhuma permissao e concedida
automaticamente. O proxy valida a sessao e o recurso; Render bloqueia escritas.
A leitura mensal continua atualizando consolidacoes mensais, sem confirmar cards
diarios ou importar o historico por efeito colateral.

`GET /api/vendas/diario/status-leitura` permite acompanhar a fila sem recarregar
os dados do relatorio. Ele usa o mesmo item individual
`workflow:vendas_diario_importar`; `manual_pendente=true` indica que a leitura
completa pedida pelo botao ainda aguarda o termino da varredura atual.

`GET /api/vendas/diario/importacoes` retorna as 30 cargas recentes e ate 100
pendencias, alem do total por tipo e da quantidade de duplicidades. A tabela
**Ultimas importacoes** mostra na coluna Competencia o intervalo real de cada
carga, calculado pelas linhas importadas e pendentes. Por exemplo, de 01/12/2026
a 05/12/2026 aparece `1-5/12/26`; sem datas reais, preserva as competencias
mensais existentes. A rota
`POST /api/vendas/diario/importacoes/pendencias/<id>/decidir` recebe
`{"acao":"confirmar"}` ou `{"acao":"rejeitar"}`. A rota
`POST /api/vendas/diario/importacoes/pendencias/rejeitar-duplicados` rejeita de
uma vez apenas `duplicada_base` e `duplicada_entre_fontes`. As rotas usam o mesmo
recurso e o mesmo bloqueio individual de `workflow:vendas_diario_importar`; a
decisao registra usuario e horario e invalida os caches quando acrescenta a
segunda ocorrencia.
