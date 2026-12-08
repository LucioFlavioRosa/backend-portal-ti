# 5. Regras de negócio

Todas as regras estão implementadas em `banco/visoes.sql` e `banco/consultas.sql` e foram conferidas com os exports reais. Os números citados são os de 24/11/2026 e estão em `referencia/valores-de-conferencia.json`.

## Data de referência

Os cálculos de tempo usam a `data_referencia` da importação ativa do inventário (`data_ref` em `vw_item`), não a data do dia. Assim, "sem uso há mais de 90 dias" continua correto quando o export tem alguns dias.

## Origem

| Origem | Regra | Total |
|---|---|---|
| `tenant` | Agente do inventário com `publisher_type = 'Shared'` | 2.563 |
| `catalogo` | Agente do inventário com qualquer outro `publisher_type` (Microsoft, terceiros, LOB) | 434 |
| `fora_inventario` | Identificador dos relatórios de consumo ou de uso que não existe no inventário | 92 |

## Recorte (critério C)

O painel Base360 separa os agentes em confirmados e recortados. Um agente é confirmado quando há, ao mesmo tempo, evidência de ambiente do tenant e de criação interna.

- **Com o arquivo de classificação carregado**: usa-se o grupo do arquivo. Texto que contém "confirmado" vira `confirmado`; qualquer outro vira `recortado`. Total confirmado: 2.257.
- **Sem o arquivo**: regra simplificada. Confirmado é o agente `Shared` com `creator_upn` ou `creator_id` preenchido; os demais são recortados. Essa regra dá 2.251, seis a menos que o Base360, que também aceita o publisher corroborado por outro registro (pendência P2).
- Itens fora do inventário são sempre `recortado`.

## Responsável e empresa

- O responsável é o e-mail atribuído no portal (`agente_governanca.responsavel_email`) ou, se não houver, o dono do arquivo (`owner_upn`). Para itens só do consumo, é o usuário com mais créditos no relatório por usuário.
- `responsavel_origem` diz de onde veio o e-mail: `portal`, `inventario` ou `consumo`. Quando for `consumo`, a ficha apresenta a pessoa como "principal usuário no relatório de consumo", não como dona.
- `tem_dono` é verdadeiro quando há responsável.
- `empresa` é o domínio do e-mail do responsável.
- Para agentes de catálogo, a tela mostra o fornecedor (`publisher`, ou "Microsoft" para `FirstParty`) no lugar da empresa.

## Alertas

| Código | Nome | Severidade | Regra | Total |
|---|---|---|---|---|
| `sem_dono` | Sem dono | Alta | `origem = tenant` e sem responsável | 594 |
| `sp_sem_dono` | Lê SharePoint sem dono | Alta | `origem = tenant`, lê SharePoint ou OneDrive e não tem responsável | 66 |
| `consumo_alto` | Consumo alto | Alta | Mais de 5.000 créditos faturados em 180 dias | 6 |
| `sem_uso` | Sem uso registrado | Média | `origem = tenant` e sem data de último uso | 1.671 |
| `parado_90d` | Parado há mais de 90 dias | Média | `origem = tenant` e último uso anterior a `data_ref - 90 dias` | 271 |
| `fora_inventario` | Fora do inventário | Média | `origem = fora_inventario` | 92 |
| `sem_descricao` | Sem descrição | Baixa | `origem = tenant` e descrição vazia | 500 |
| `desativacao` | Marcado para desativação | Baixa | Marcado pela governança no portal | 0 |

O limite de 5.000 créditos deve ser configurável. Um item pode ter vários alertas.

## Lacunas de cadastro (gráfico)

Percentuais sobre os agentes de origem `tenant`.

| Lacuna | Regra | Total | Filtro na lista |
|---|---|---|---|
| Sem rótulo de sensibilidade | `sensibilidade` vazia | 2.563 | `lacuna=sem_sensibilidade` |
| Sem nenhum uso registrado | alerta `sem_uso` | 1.671 | `alerta=sem_uso` |
| Sem uso e criado há mais de 90 dias | sem último uso e `criado_em` até `data_ref - 91 dias` (em UTC) | 1.237 | `lacuna=sem_uso_antigo` |
| Em rascunho (não publicado) | `status = 'Draft'` | 1.112 | `status=Draft&origem=tenant` |
| Nome repetido em outro agente | outro agente `tenant` tem o mesmo nome, sem diferenciar maiúsculas; nome vazio conta como um nome | 1.027 | `lacuna=nome_repetido` |
| Sem dono identificado | alerta `sem_dono` | 594 | `alerta=sem_dono` |
| Sem descrição | alerta `sem_descricao` | 500 | `alerta=sem_descricao` |
| Sem instruções no export | `instrucoes` vazia | 383 | `lacuna=sem_instrucoes` |
| Lê SharePoint/OneDrive e não tem dono | alerta `sp_sem_dono` | 66 | `alerta=sp_sem_dono` |

## Capacidades (gráfico)

Sobre os agentes de origem `tenant`: interpretador de código (1.322), geração de imagens (1.223), leitura de SharePoint/OneDrive (620), arquivos carregados (161), ações e conectores (131). Filtro na lista: `capacidade=codigo|imagens|sharepoint|arquivos|acoes`, junto com `origem=tenant`. O filtro `capacidade` sozinho também alcança agentes de catálogo.

## Indicadores da visão geral

| Indicador | Regra | Valor |
|---|---|---|
| Registros no inventário | Linhas do inventário ativo | 2.997 |
| Criados por usuários do tenant | `origem = tenant` | 2.563 |
| Donos distintos | Responsáveis distintos entre os `tenant` | 713 |
| Com uso registrado | `tenant` com último uso, e % sobre os `tenant` | 892 (34,8%) |
| Usados nos últimos 30 dias | `tenant` com último uso a partir de `data_ref - 30 dias` | 318 |
| Sem dono | alerta `sem_dono` | 594 (23,2%) |
| Usuários ativos e sessões | Linhas e soma de sessões de `usuario_ativo` | 456 e 7.905 |
| % das sessões de um único usuário | Maior valor de sessões sobre o total | 53,6% |
| Créditos faturados e não faturados | Soma de `consumo_agente` | 211.367,6 e 1.911.181,2 |
| % do faturado nos três maiores | Três maiores `agent_id` por créditos faturados | 82,4% |
| Maior dia | Maior soma diária de `consumo_ambiente_dia` sobre o total | 49,8% (06/10/2026) |

## Gráficos e tabelas

Cada um tem um bloco em `banco/consultas.sql`:

| Tela | Bloco |
|---|---|
| Por plataforma e status | `@plataformas` |
| Criados por mês | `@criacao_mensal` (mês em UTC, a partir de janeiro de 2025; o corte de início pode virar parâmetro) |
| Etapas do recorte | `@funil` |
| Categorias por eixo | `@categorias` (só `recorte = confirmado`) |
| Lacunas, capacidades, alertas | `@lacunas`, `@capacidades`, `@alertas` |
| Agentes declarativos com mais respostas | `@adocao_top` |
| Empresas | `@empresas` |
| Créditos por dia | `@consumo_diario` |
| Detalhe de um dia | `@consumo_dia_por_ambiente` |
| Créditos por modelo e por recurso | `@consumo_por_modelo`, `@consumo_por_recurso` |
| Detalhe de um modelo ou recurso | `@consumo_agentes_de_um_modelo` |
| Doze agentes com mais créditos faturados | `@consumo_top_agentes` |
| Lista do inventário | `@inventario_lista` |

Regras específicas:

- **Nome do agente no consumo**: quando o mesmo `agent_id` tem mais de um nome, vale o nome com mais créditos.
- **Ambiente no consumo**: quando o agente consome em mais de um ambiente, a tabela mostra o de maior consumo.
- **Modelo e recurso vazios** aparecem como "(modelo não informado)" e "(não informado)".
- **Fluxos**: `tipo = 'Fluxo'` quando alguma linha de consumo do identificador tem `produto = 'Power Automate'`. São 25 no export real.

## Diferenças conhecidas em relação ao painel de análise e ao protótipo

O protótipo traz números fixos calculados na análise inicial. Quatro deles mudam um pouco com as regras deste documento, que são as que valem:

| Número | No protótipo | Com estas regras | Motivo |
|---|---|---|---|
| Itens fora do inventário | 93 | 92 | O Base360 conta 3.090 identificadores canônicos; a ligação por `bot_id` e `title_id` encontra 3.089 |
| Agentes com cobrança | 65 | 52 | O protótipo contava por nome e ambiente; a regra conta por `agent_id` |
| % do faturado nos três maiores | 81,7% | 82,4% | Mesma razão |
| Etapas finais do funil | 876 com evidência de uso, 64 com consumo | 869 confirmados com uso registrado, 66 confirmados com consumo | O Base360 considera outras evidências de uso; a regra usa a data de último uso e os créditos do par agente + ambiente |
