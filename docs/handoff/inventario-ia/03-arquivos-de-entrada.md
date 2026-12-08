# 3. Arquivos de entrada

São nove tipos de arquivo. As regras abaixo foram extraídas dos exports reais de 24/11/2026 e estão implementadas, uma a uma, em `referencia/parser_referencia.py`. Em caso de dúvida entre este texto e o parser, vale o parser, que foi executado contra os arquivos reais.

## Regras comuns aos CSVs

- Codificação UTF-8 com BOM. Separador vírgula. Campos entre aspas podem conter vírgulas, aspas duplicadas e **quebras de linha** (a coluna de instruções do inventário tem textos longos com várias linhas). Use um leitor de CSV de verdade, nunca divisão por linha.
- O nome do arquivo muda a cada exportação (data, hora, sufixos como ` 2` e ` (1)`). **O tipo é detectado pelo cabeçalho**, não pelo nome.
- Linhas totalmente vazias são ignoradas.
- Texto vazio vira nulo. E-mails e identificadores são gravados em minúsculas. O GUID `00000000-0000-0000-0000-000000000000` significa ausência e vira nulo.
- Uma linha que não converte é rejeitada, com número e motivo, sem derrubar o arquivo.

## Detecção do tipo

O tipo é o primeiro, na ordem abaixo, cujas colunas de assinatura estão todas no cabeçalho.

| Tipo | Colunas de assinatura |
|---|---|
| `inventario_agentes` | Title ID, Bot Id, Publisher Type, Platform, Creator UPN |
| `declarativos_usuarios_agentes` | ID do Agente, Nome do agente, Tipo de criador, Nome de usuário, Respostas enviadas aos usuários |
| `declarativos_agentes` | ID do Agente, Nome do agente, Tipo de criador, Usuários ativos (licenciados), Respostas enviadas aos usuários |
| `declarativos_usuarios` | Nome de usuário, Nome de exibição, Número de agentes usados, Respostas de agente recebidas |
| `usuarios_ativos` | User Principal Name, Total Agents Used, Total Sessions, Last Activity Date |
| `consumo_ambiente` | BillingPlan Id, Environment Id, Capacity Type, Prepaid Consumed Quantity, Usage Date |
| `consumo_agente` | Agent Name, Agent Id, Product, AI Feature/Billable Feature, Billed credit, Non-billed credit |
| `consumo_usuario` | User Id, User Email, Agent Id, Billable credit used, Credits used, M365 Copilot Licensed |
| `classificacao_base360` | Arquivo HTML que contém `<script id="mainData" type="application/json">` |

Os três relatórios de agentes declarativos vieram com cabeçalho em português porque foram exportados com a interface nesse idioma. Mantenha as assinaturas em uma tabela de configuração, para aceitar a variante em inglês quando ela aparecer (pendência P6).

## 3.1 `inventario_agentes` → `agente_inventario`

Exemplo de nome: `Agents_2026-11-24_15_01_59.csv`. Uma linha por agente registrado no tenant. 47 colunas, 2.997 linhas no export real.

| Coluna do arquivo | Coluna no banco | Conversão |
|---|---|---|
| Name | `nome` | Texto; pode vir vazio |
| Status | `status` | `Available`, `Draft` ou `Not activated` |
| Channel | `canais` | Lista separada por `;` |
| Date created, Last Modified | `criado_em`, `modificado_em` | `AAAA-MM-DD HH:MM:SSZ`, em UTC |
| Publisher | `publisher` | Texto |
| Publisher Type | `publisher_type` | `Shared`, `FirstParty`, `ThirdParty` ou `LOB` |
| Version | `versao` | Texto |
| Owner | `owner_upn` | E-mail em minúsculas |
| Description | `descricao` | Texto; pode conter HTML simples |
| Platform | `plataforma` | Vazio para agentes de catálogo |
| Creator Id | `creator_id` | GUID; GUID nulo vira nulo |
| Creator UPN | `creator_upn` | E-mail em minúsculas |
| Environment Id | `environment_id` | Minúsculas (`Default-…` vem com caixa mista) |
| Bot Id | `bot_id` | GUID em minúsculas; liga ao consumo |
| Foundry resource Id | `foundry_resource_id` | Texto |
| Custom actions | `tem_custom_actions` | `Yes` → verdadeiro |
| Custom action list | `custom_actions` | JSON: lista de `{name, description}` |
| Title ID | `title_id` | **Chave**. Prefixos `T_` e `P_` |
| Entra agent ID | `entra_agent_id` | GUID |
| Sensitivity | `sensibilidade` | Hoje sempre vazio |
| Can read OneDrive and Sharepoint items | `le_sharepoint_onedrive` | `Yes` → verdadeiro |
| OneDrive and Sharepoint items | `itens_sharepoint_onedrive` | Lista de URLs separada por `;` |
| Can extend to Graph connector | `pode_graph_connector` | `Yes` → verdadeiro |
| Can generate images using user prompt | `gera_imagens` | `Yes` → verdadeiro |
| Can use code interpreter | `usa_code_interpreter` | `Yes` → verdadeiro |
| Contains uploaded files | `tem_arquivos` | `Yes` → verdadeiro |
| Uploaded files | `arquivos_carregados` | Lista separada por `;` |
| Instructions | `instrucoes` | Texto longo, com quebras de linha |
| Groups shared, Users shared | `grupos_compartilhados`, `usuarios_compartilhados` | Inteiro |
| Deployment | `deployment` | Texto |
| Run Time | `run_time` | Decimal com ponto |
| Risks | `riscos` | Inteiro; hoje sempre 0 |
| Active Users, Total sessions | `usuarios_ativos`, `total_sessoes` | Inteiro; vazio quando não há uso |
| Exception rate | `taxa_excecao_pct` | `6.78%` → 6.78 |
| Last used | `ultimo_uso` | Data, a partir de `AAAA-MM-DD 00:00:00Z` |
| Can read OneDrive files, OneDrive files, OneDrive sites, Can read Sharepoint sites and files, Sharepoint files, Sharepoint sites, Graph connector details, Suggested Prompts, Tags | `colunas_extras` | Hoje sempre vazias; se vierem preenchidas, guardar o valor bruto em JSON |

Validações: `Title ID` obrigatório e único no arquivo. Aviso `sensibilidade_vazia` quando nenhum agente traz rótulo.

## 3.2 Relatórios de agentes declarativos (30 dias)

Números inteiros vêm com **ponto como separador de milhar** (`2.587` é dois mil quinhentos e oitenta e sete). Datas vêm por extenso em português: `24 de nov. de 2026`, `5 de nov. de 2026` (dia com um ou dois dígitos, mês abreviado com ponto).

**`declarativos_agentes` → `agente_declarativo_uso`** (exemplo: `DeclarativeAgents_Agentes_30_….csv`)

| Coluna do arquivo | Coluna no banco |
|---|---|
| ID do Agente | `agent_id` (mesmo formato do `title_id`) |
| Nome do agente | `nome` |
| Tipo de criador | `tipo_criador` (criado pela Microsoft, pelo usuário, por terceiros) |
| Usuários ativos (licenciados) | `usuarios_ativos_licenciados` |
| Usuários ativos (não licenciados) | `usuarios_ativos_nao_licenciados` |
| Respostas enviadas aos usuários | `respostas` |
| Data da última atividade (UTC) | `ultima_atividade` |

**`declarativos_usuarios` → `usuario_declarativo_uso`**: Nome de usuário → `upn`; Nome de exibição → `nome_exibicao`; Número de agentes usados → `agentes_usados`; Respostas de agente recebidas → `respostas`; Data da última atividade (UTC) → `ultima_atividade`.

**`declarativos_usuarios_agentes` → `usuario_agente_declarativo_uso`**: ID do Agente → `agent_id`; Nome do agente → `nome_agente`; Tipo de criador → `tipo_criador`; Nome de usuário → `upn`; Respostas enviadas aos usuários → `respostas`; Data da última atividade (UTC) → `ultima_atividade`.

## 3.3 `usuarios_ativos` → `usuario_ativo`

Exemplo: `active_users_2026-11-24_150252.csv`. Colunas: User Principal Name → `upn`; Total Agents Used → `agentes_usados`; Total Sessions → `sessoes`; Last Activity Date → `ultima_atividade`.

**Armadilha de data.** A última atividade vem em dois formatos no mesmo arquivo:

- `24/11/2026 14:56:16` (dia/mês/ano com hora);
- `2026-05-11`, quando o dia é menor ou igual a 12. Aqui **dia e mês estão trocados**: o valor significa 5 de novembro de 2026.

No export real, 130 das 456 linhas vieram no segundo formato. Regra:

1. Leia as linhas do formato completo e calcule a janela do arquivo (menor e maior data), com 31 dias de folga para cada lado.
2. Para cada linha no formato curto, interprete como `AAAA-DD-MM`. Se a data cair na janela, use-a e marque `data_corrigida`.
3. Se não cair, tente `AAAA-MM-DD`. Se cair, use-a.
4. Se nenhuma leitura cair na janela, rejeite a linha.

A importação gera o aviso `data_dia_mes_trocados` com a quantidade de linhas convertidas. O horário é o local do export, sem fuso.

## 3.4 Relatórios de consumo do Copilot Studio (180 dias)

Decimais com ponto (`3006.12`).

**`consumo_ambiente` → `consumo_ambiente_dia`** (exemplo: `EntitlementConsumptionTenantDetailsReport_MCSMessages_180 2.csv`). Uma linha por ambiente e dia.

| Coluna do arquivo | Coluna no banco | Conversão |
|---|---|---|
| BillingPlan Id, BillingPlan Name | `billing_plan_id`, `billing_plan_nome` | GUID nulo vira nulo |
| Environment Id, Environment Name | `environment_id`, `environment_nome` | Id em minúsculas |
| Capacity Type | `tipo_capacidade` | Texto |
| Entitled Quantity | `quantidade_contratada` | Decimal |
| Prepaid Consumed Quantity | `consumo_pre_pago` | Decimal |
| Pay as you go Consumed Quantity | `consumo_payg` | Decimal |
| Usage Date | `data_uso` | `5/29/2026 12:00:00 AM` (mês/dia/ano, formato americano) → data |

**`consumo_agente` → `consumo_agente`** (exemplo: `EntitlementConsumptionTenantPerAgentDetailsReport_MCSMessages_180 (1).csv`). Uma linha por combinação de agente, recurso, canal, ferramenta, modelo e ambiente; o mesmo agente aparece em várias linhas.

| Coluna do arquivo | Coluna no banco |
|---|---|
| Agent Name | `agent_nome` |
| Agent Id | `agent_id` (minúsculas; igual ao `bot_id` do inventário) |
| Product | `produto` (`Copilot Studio` ou `Power Automate`) |
| AI Feature/Billable Feature | `recurso` |
| Billed credit, Non-billed credit | `creditos_faturados`, `creditos_nao_faturados` |
| Channel, Knowledge Sources, Tool Used, LLM Model, Scenario Name | `canal`, `fontes_conhecimento`, `ferramenta`, `modelo_llm`, `cenario` |
| Environment Id, Environment Name | `environment_id`, `environment_nome` |

Linhas com `Product = Power Automate` são fluxos. O mesmo `Agent Id` pode aparecer com nomes diferentes (o agente foi renomeado).

**`consumo_usuario` → `consumo_usuario`** (exemplo: `EntitlementConsumptionTenantPerUserDetailsReport_MCSMessages_180 2.csv`): User Id → `user_id`; User Email → `user_email`; Agent Id → `agent_id`; Agent Name → `agent_nome`; Billable credit used → `creditos_faturaveis`; Credits used → `creditos_usados`; M365 Copilot Licensed (`True`/`False`) → `licenca_m365_copilot`.

Linhas com GUID nulo em User Id são consumo sem usuário atribuído: ficam com `user_id` nulo e geram o aviso `consumo_sem_usuario` (49 linhas no export real).

Os três relatórios de consumo **não fecham entre si** (178.289 créditos no relatório por ambiente, 211.368 faturados no relatório por agente, 217.652 faturáveis no relatório por usuário). Cada tela usa um deles; não some um com o outro.

## 3.5 `classificacao_base360` → `classificacao_agente`

Arquivo HTML do painel Base360 (exemplo: `AEGEA_Base360_Agentes_IA_CriterioC_FINAL_VALIDADO_2026-11-24.html`, 19 MB). Ele embute dois blocos JSON:

- `<script id="mainData" type="application/json">`: lista dos agentes confirmados;
- `<script id="cutData" type="application/json">`: lista dos agentes recortados.

Leia os dois blocos e grave um registro por objeto:

| Campo do JSON | Coluna no banco |
|---|---|
| Agent_ID_Canonico | `agent_id_canonico` (obrigatório) |
| Title_ID | `title_id` |
| Agent_ID_Consumo | `agent_id_consumo` (minúsculas) |
| Nome | `nome` |
| Grupo_Criterio_C | `grupo_criterio_c` |
| Motivo_Recorte | `motivo_recorte` |
| Camada_Tecnologica | `camada_tecnologica` |
| Categoria_Matriz | `categoria` |
| Categoria_Secundaria | `categoria_secundaria` |
| Eixo_Valor | `eixo_valor` |
| Confianca_Categoria, Confianca_Eixo | `confianca_categoria`, `confianca_eixo` |
| Justificativa_Classificacao | `justificativa` |

Os demais campos do JSON repetem o inventário e os relatórios e não são gravados. Não renderize nem execute o HTML; trate-o como texto.

## Validações que rejeitam o arquivo inteiro

- Tipo não reconhecido pelo cabeçalho.
- Nenhuma linha válida.
- Mais de 5% das linhas rejeitadas (limite configurável).
- No HTML, ausência de um dos dois blocos JSON.

## Arquivos de teste

`fixtures/` tem um arquivo sintético por tipo, com o cabeçalho real e linhas fictícias que cobrem os casos acima: instruções com quebra de linha, descrição com aspas, identificadores em caixa mista, GUID nulo, número com ponto de milhar, os dois formatos de data dos usuários ativos (com uma linha inválida), fluxo do Power Automate, agente só no consumo e agente declarativo fora do inventário.
