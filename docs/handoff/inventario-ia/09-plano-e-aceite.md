# 9. Plano de implementação e aceite

As fases são as do `PROMPT_CLAUDE_CODE.md`. Cada item abaixo deve aparecer no `PLANO_DE_REUSO.md` com a indicação do que será reaproveitado (com o caminho no repositório) e do que será criado.

## Fase 0 · Reconhecimento

- [ ] Identificar a pilha e a organização do backend e do frontend.
- [ ] Levantar como o portal faz: autenticação e perfis, migrations, acesso a banco, upload, blob storage, tarefas em segundo plano, erros, log, testes.
- [ ] Levantar no frontend: roteamento, layout de abas, cliente de API, tabela, paginação, filtros, modal, aviso, upload, gráficos.
- [ ] Preencher `PLANO_DE_REUSO.md` e listar dúvidas e dependências novas.
- [ ] Parar e pedir aprovação.

## Fase 1 · Banco

- [ ] Migration das doze tabelas de `banco/schema.sql`, no schema e no padrão de nomes do portal.
- [ ] Migration das três visões de `banco/visoes.sql`.
- [ ] Índice único parcial que garante uma importação ativa por tipo.
- [ ] Teste: carregar as fixtures já convertidas e conferir `vw_item` com `fixtures/esperado.json` (11 itens, 1 fluxo, 3 fora do inventário).

## Fase 2 · Importação

- [ ] Leitura dos nove tipos de arquivo conforme `03-arquivos-de-entrada.md`, na linguagem do backend.
- [ ] Detecção do tipo pelo cabeçalho, com assinaturas em configuração.
- [ ] Endpoint de upload: grava o original no blob, cria o registro e dispara a tarefa.
- [ ] Tarefa em segundo plano: validar, decidir entre rejeitar, pedir confirmação ou seguir, carregar e ativar.
- [ ] Troca atômica da importação ativa e limpeza das linhas em caso de falha.
- [ ] Endpoints de consulta, confirmação, cancelamento, reativação, histórico e download do original.
- [ ] Permissão do perfil Administração em todos eles.
- [ ] Testes com cada arquivo de `fixtures/` (tabela abaixo).

## Fase 3 · API de leitura

- [ ] `GET /painel`, com indicadores, os onze conjuntos de dados dos gráficos e a situação das fontes.
- [ ] `GET /painel/temas/{tema}` para os quatro temas.
- [ ] `GET /consumo/detalhe` para dia, modelo e recurso.
- [ ] `GET /itens`, com todos os filtros, ordenação e paginação.
- [ ] `GET /itens/filtros`, `GET /itens/exportacao`, `GET /itens/{chave}`, `GET /alertas`.
- [ ] Comportamento sem dados: respostas vazias e coerentes quando não há importação ativa.
- [ ] Testes comparando cada resposta com o bloco correspondente de `fixtures/esperado.json`.
- [ ] Teste dos destinos de clique: para cada entrada do bloco `cliques` de `fixtures/esperado.json`, `GET /itens` com o filtro devolve o total indicado.

## Fase 4 · Frontend

- [ ] Entrada da aba no portal, com menu secundário e rotas.
- [ ] Página Arquivos: situação por tipo, envio de vários arquivos, acompanhamento, confirmação, histórico.
- [ ] Visão geral: frase de abertura, seis indicadores, onze gráficos clicáveis, quadro de fontes.
- [ ] Quatro páginas de tema e o quadro de detalhe do consumo.
- [ ] Lista com busca, filtros, etiquetas, ordenação, paginação, exportação e filtros na URL.
- [ ] Ficha do item.
- [ ] Página de alertas.
- [ ] Estados de carregando, vazio e erro em todas as páginas.
- [ ] Testes listados em `08-frontend.md`.

## Fase 5 · Ações de governança

- [ ] `PUT /itens/{chave}/responsavel`, `POST /itens/{chave}/revisoes`, `PUT /itens/{chave}/desativacao`.
- [ ] Gravação em `agente_governanca` e em `agente_evento`, com o usuário autenticado como autor.
- [ ] Diálogos e botões na ficha, visíveis só para o perfil Governança.
- [ ] Histórico na ficha.
- [ ] Teste: uma ação registrada continua valendo depois de uma nova importação do inventário.

## Fase 6 · Conferência com dados reais

- [ ] Em ambiente de teste, enviar os nove exports de 24/11/2026 pela página Arquivos.
- [ ] Comparar as telas com `referencia/valores-de-conferencia.json` e registrar qualquer diferença.
- [ ] Remover os dados de teste do ambiente se ele não for o definitivo.

## Critérios de aceite

### Upload e importação

| # | Critério |
|---|---|
| CA-01 | Enviar os nove arquivos de `fixtures/` de uma vez cria nove importações; cada uma chega a `concluido` ou a `aguardando_confirmacao` |
| CA-02 | O tipo de cada arquivo é reconhecido pelo cabeçalho, mesmo com o arquivo renomeado |
| CA-03 | Um CSV com cabeçalho desconhecido termina em `rejeitado`, com mensagem que diz o motivo, e nada é carregado |
| CA-04 | Com o limite de rejeição em 25% (ver nota no fim deste documento), o arquivo de usuários ativos das fixtures pede confirmação, mostrando 2 datas convertidas e 1 linha rejeitada; ao confirmar, importa 4 linhas |
| CA-05 | O original de cada importação, inclusive rejeitada, está no blob e pode ser baixado pelo histórico |
| CA-06 | Durante o processamento de um novo inventário, as telas continuam mostrando o anterior; ao concluir, passam a mostrar o novo |
| CA-07 | Se a carga falhar no meio, a importação fica em `falhou`, nenhuma linha dela permanece e a importação ativa anterior continua ativa |
| CA-08 | Reenviar um arquivo idêntico a um já concluído pede confirmação |
| CA-09 | Reativar uma importação concluída troca a ativa, e as telas refletem a troca |
| CA-10 | Só o perfil Administração vê a página Arquivos e consegue chamar os endpoints de importação |

### Leitura

| # | Critério |
|---|---|
| CA-11 | Com as fixtures carregadas e data de referência 2026-11-24, as respostas da API reproduzem os blocos de `fixtures/esperado.json` |
| CA-12 | Com os exports reais, os indicadores batem com `referencia/valores-de-conferencia.json`: 2.997 registros, 2.563 criados no tenant, 892 com uso, 594 sem dono, 456 usuários ativos, 211.367,6 créditos faturados |
| CA-13 | Com os exports reais, os alertas somam 594, 66, 6, 1.671, 271, 92, 500 e 0, na ordem de `05-regras-de-negocio.md` |
| CA-14 | Clicar em qualquer barra da visão geral abre a lista, a ficha ou o detalhe de consumo indicado em `02-telas-e-comportamento.md`, e o total da lista é igual ao valor da barra. Os pares de filtro e total estão no bloco `cliques` de `fixtures/esperado.json` (47 casos) e de `referencia/valores-de-conferencia.json` (78 casos) |
| CA-15 | Os filtros da lista se combinam, aparecem na URL e sobrevivem a recarregar a página e a voltar da ficha |
| CA-16 | A exportação em CSV traz exatamente os itens do filtro atual, em UTF-8 com BOM e separador ponto e vírgula |
| CA-17 | Sem nenhum arquivo carregado, a visão geral e a lista mostram o convite para enviar arquivos, sem erro |
| CA-18 | Só com o inventário carregado, a visão geral funciona; os quadros de adoção, consumo e categorias dizem qual arquivo falta |
| CA-19 | Nenhuma resposta da API traz o texto das instruções dos agentes |

### Governança

| # | Critério |
|---|---|
| CA-20 | Atribuir responsável a um item sem dono remove os alertas "Sem dono" e "Lê SharePoint sem dono" do item e reduz os totais |
| CA-21 | Pedir revisão de um item sem responsável é recusado com mensagem que orienta a atribuir um |
| CA-22 | Marcar para desativação cria o alerta no item; desfazer remove |
| CA-23 | Cada ação aparece no histórico da ficha com autor e data |
| CA-24 | Depois de importar um novo inventário, responsável atribuído, marcação e histórico continuam no item |
| CA-25 | O perfil Leitura não vê os botões de ação, e a API recusa as chamadas |

### Qualidade

| # | Critério |
|---|---|
| CA-26 | A aba usa o layout e os componentes do portal; nenhuma dependência nova entrou sem aprovação |
| CA-27 | Todas as interações funcionam por teclado, com foco visível |
| CA-28 | Os logs da importação não contêm e-mails, nomes de pessoas nem conteúdo de linhas |
| CA-29 | Os testes que já existiam no portal continuam passando |

## Resultado esperado dos arquivos de `fixtures/`

| Arquivo | Tipo | Linhas importadas | Rejeitadas | Avisos |
|---|---|---|---|---|
| `inventario_agentes.csv` | `inventario_agentes` | 8 | 0 | `sensibilidade_vazia` (8) |
| `declarativos_agentes.csv` | `declarativos_agentes` | 4 | 0 | — |
| `declarativos_usuarios.csv` | `declarativos_usuarios` | 3 | 0 | — |
| `declarativos_usuarios_agentes.csv` | `declarativos_usuarios_agentes` | 4 | 0 | — |
| `usuarios_ativos.csv` | `usuarios_ativos` | 4 | 1 | `data_dia_mes_trocados` (2) |
| `consumo_ambiente.csv` | `consumo_ambiente` | 5 | 0 | — |
| `consumo_agente.csv` | `consumo_agente` | 6 | 0 | — |
| `consumo_usuario.csv` | `consumo_usuario` | 4 | 0 | `consumo_sem_usuario` (1) |
| `classificacao_base360.html` | `classificacao_base360` | 9 | 0 | — |

Com tudo carregado e data de referência 2026-11-24: 11 itens (8 do inventário e 3 fora dele, sendo 1 fluxo); 6 criados no tenant; 2 sem dono; 3 sem uso; 4 confirmados; 6.035,5 créditos faturados. O detalhe está em `fixtures/esperado.json`.

O limite de 5% de linhas rejeitadas faria o arquivo de usuários ativos das fixtures (1 em 5) ser rejeitado. Nos testes automatizados, configure o limite para 25% ou trate esse arquivo com o limite desligado; o caso existe para exercitar a rejeição de linha e a confirmação.

## Como conferir o parser de referência

```bash
python referencia/parser_referencia.py fixtures/usuarios_ativos.csv
python referencia/parser_referencia.py fixtures/inventario_agentes.csv --jsonl saida.jsonl
```

O primeiro comando mostra o tipo detectado, as contagens, os avisos e as linhas rejeitadas. O segundo grava as linhas convertidas, uma por linha em JSON, com as chaves iguais aos nomes das colunas do banco. Serve para comparar a saída da implementação do backend com a da referência.
