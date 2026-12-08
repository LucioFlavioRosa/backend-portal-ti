# 2. Telas e comportamento

O protótipo `referencia/prototipo-inventario-agentes-ia.html` mostra todas as telas abaixo em funcionamento. Abra-o no navegador ao ler este documento. O que muda na implementação real está na última seção.

## Mapa de navegação

```
Visão geral ──┬─> Origem e crescimento ─┐
              ├─> Classificação ────────┤
              ├─> Governança (Alertas) ─┼─> Inventário (lista filtrada) ─> Ficha do item
              ├─> Adoção ───────────────┤
              └─> Consumo ──────────────┘
Arquivos (upload)   · acessível pelo menu da aba e pelo quadro "Fontes de dados" da visão geral
```

Menu da aba: **Visão geral**, **Inventário**, **Alertas**, **Arquivos**. As páginas de tema não ficam no menu; chega-se a elas pela visão geral e alterna-se entre elas por uma barra de temas no topo da página. Na ficha, o menu mantém **Inventário** marcado; nas páginas de tema, **Visão geral**.

## 2.1 Visão geral

Retrato do tenant na data de referência. Fonte: `GET /painel`.

- **Frase de abertura** com quatro números: agentes criados no tenant, % sem uso, % sem dono, % do faturado nos três maiores.
- **Seis indicadores**: registros no inventário; criados por usuários do tenant; com uso registrado; sem dono; usuários ativos em 30 dias; créditos faturados em 180 dias. Três têm atalho para a lista: com uso (`uso=com&origem=tenant`), sem dono (`alerta=sem_dono`), créditos (`alerta=consumo_alto`).
- **Cinco seções**, cada uma com botão "Ver detalhes" para a página do tema e os gráficos abaixo.
- **Quadro de fontes**: quantos tipos de arquivo estão carregados e atalho para a página de arquivos.

Todas as barras são clicáveis:

| Seção | Gráfico | Tipo | Clique na barra |
|---|---|---|---|
| De onde vêm os agentes | Por plataforma e status | Barras horizontais empilhadas (disponíveis, rascunhos, não ativados) | Lista com `plataforma` e `origem=tenant,catalogo` |
| | Criados por mês desde 2025 | Barras verticais empilhadas por plataforma | Lista com `mes=AAAA-MM` |
| Do universo bruto ao que tem uso | Quantos sobram em cada etapa | Barras horizontais | Lista com o recorte da etapa, na ordem das seis barras: sem filtro; `origem=tenant,catalogo`; `origem=tenant`; `recorte=confirmado`; `recorte=confirmado&uso=com`; `recorte=confirmado&consumo=com` |
| | Para que servem os confirmados | Barras horizontais empilhadas por eixo de valor | Lista com `categoria` e `recorte=confirmado` |
| Lacunas de cadastro e superfície de acesso | O que falta no cadastro | Barras horizontais, % sobre os criados no tenant | Lista com o `alerta` ou a `lacuna` correspondente; rascunho usa `status=Draft&origem=tenant` |
| | O que os agentes podem fazer | Barras horizontais | Lista com `capacidade` e `origem=tenant` |
| Adoção nos últimos 30 dias | Agentes declarativos com mais respostas | Barras horizontais, cor por criador | Ficha do agente |
| | Agentes criados por empresa | Barras horizontais, dez maiores | Lista com `empresa` e `origem=tenant` |
| Consumo de créditos em 180 dias | Créditos por dia | Barras verticais (pré-pago, pay-as-you-go) | Página de consumo com o detalhe do dia |
| | Créditos por modelo de IA | Barras horizontais (faturados, não faturados) | Página de consumo com o detalhe do modelo |
| | Créditos por recurso cobrado | Idem | Página de consumo com o detalhe do recurso |

O filtro de destino sempre repete o universo que a barra conta (por exemplo, só os criados no tenant), para que o total da lista seja igual ao valor da barra. Nas linhas de plataformas, funil, categorias, lacunas, capacidades e empresas, a API já devolve esses parâmetros no campo `filtro`.

Dias sem consumo não são clicáveis. Um agente do gráfico de adoção que não esteja no inventário abre a ficha do item fora do inventário.

## 2.2 Páginas de tema

Cada página tem: voltar à visão geral, barra de temas (Origem e crescimento, Classificação, Governança, Adoção, Consumo), título, quatro indicadores e tabelas. "Governança" na barra leva à página de alertas.

| Página | Fonte | Conteúdo |
|---|---|---|
| Origem e crescimento | `GET /painel/temas/origem` | Indicadores; gráfico de criação por mês; tabela por plataforma (total, disponíveis, rascunhos, com uso, sem dono, atalho para a lista); os oito itens criados mais recentemente |
| Classificação | `GET /painel/temas/classificacao` | Indicadores; tabela das etapas do recorte com % do total; tabela de categorias por eixo de valor com atalho para a lista |
| Adoção | `GET /painel/temas/adocao` | Indicadores; doze agentes declarativos com mais respostas; dez empresas; oito itens com mais sessões |
| Consumo | `GET /painel/temas/consumo` e `GET /consumo/detalhe` | Indicadores; gráfico por dia; quadro de detalhe; doze agentes com mais créditos faturados; tabelas por modelo e por recurso |

**Quadro de detalhe do consumo.** Mostra uma de três coisas, conforme a seleção: ambientes que consumiram em um dia; agentes com mais créditos em um modelo; agentes com mais créditos em um recurso. A seleção vem do clique em uma barra, de um nome nas tabelas por modelo e por recurso, ou de uma caixa de seleção com os trinta dias de maior consumo (alternativa de teclado ao gráfico). Tem botão para limpar a seleção. Ao chegar pela visão geral, a página rola até o quadro e leva o foco para ele.

## 2.3 Inventário (lista)

Fonte: `GET /itens`, `GET /itens/filtros`, `GET /itens/exportacao`.

- **Busca** por nome ou identificador.
- **Filtros em caixa de seleção**: tipo, plataforma, status, empresa do dono, uso, alerta, categoria.
- **Filtros vindos dos gráficos**, mostrados como etiquetas removíveis: mês de criação, capacidade, lacuna, recorte, origem, consumo.
- **Colunas**: nome (abre a ficha) e tipo; plataforma; status; empresa do dono (ou fornecedor, para catálogo); último uso; usuários; créditos faturados; alertas (até dois, mais um contador).
- **Ordenação** por nome, último uso, usuários e créditos faturados; a ordem padrão é por sessões, decrescente. Ordenar volta para a primeira página.
- **Paginação** de dez em dez, com anterior e próxima.
- **Contagem** de itens encontrados, anunciada a leitores de tela.
- **Exportar CSV** com os itens do filtro atual.
- **Estado vazio** com botão para limpar os filtros.
- Os filtros ficam na URL, para que um link abra a mesma lista.

## 2.4 Ficha do item

Fonte: `GET /itens/{chave}`.

- Cabeçalho com nome, tipo, plataforma e status.
- Quadro de alertas do item, com o texto da regra de cada um, ou a indicação de que não há alertas.
- Quadros: **Identificação** (identificador, ambiente, canais, criado em, última alteração); **Responsável** (e-mail, empresa, compartilhado com); **Uso** (último uso e há quantos dias, usuários ativos, sessões); **Consumo em 180 dias** (faturados, não faturados); **Acessos e capacidades** (SharePoint/OneDrive e quantos itens, interpretador de código, imagens, arquivos, ações e conectores, instruções disponíveis); **Classificação** (categoria, eixo, confiança, recorte, sensibilidade); **Descrição**; **Histórico**.
- Para itens fora do inventário, o quadro de acessos explica que não há cadastro.
- Para agentes de catálogo, o responsável é o fornecedor.

Ações (perfil Governança):

| Ação | Comportamento |
|---|---|
| Atribuir ou trocar responsável | Abre um diálogo com e-mail (obrigatório, validado) e observação. Ao salvar, grava, registra no histórico e recalcula os alertas |
| Pedir revisão ao dono | Só para itens com responsável; sem responsável, mostra erro orientando a atribuir um. Registra no histórico |
| Marcar para desativação | Pede confirmação; grava a marcação, que vira um alerta do item. O botão passa a "Desfazer marcação" |

## 2.5 Alertas

Fonte: `GET /alertas`. Um cartão por regra, com severidade, nome, texto da regra, total de itens e botão "Ver no inventário". As regras estão em `05-regras-de-negocio.md`.

## 2.6 Arquivos (upload)

Descrita em `06-upload-e-importacao.md`. Substitui a tela "Fontes de dados" do protótipo.

## Estados comuns a todas as telas

- **Carregando**: usar o indicador de carregamento do portal; gráficos reservam a altura para a página não saltar.
- **Sem dados**: quando não há importação ativa do inventário, a visão geral e a lista mostram um convite para enviar os arquivos, com atalho para a página de arquivos. Quando falta só um arquivo complementar, o quadro correspondente diz qual arquivo falta.
- **Erro**: mensagem no lugar do quadro que falhou, sem derrubar o resto da página.
- **Sem permissão**: ações que o perfil não pode executar não aparecem.

## O que muda do protótipo para a implementação

| No protótipo | Na implementação |
|---|---|
| Lista com amostra de 183 itens embutida no arquivo | Lista completa, vinda do banco, com paginação no servidor |
| Totais fixos do export de 24/11/2026 | Totais calculados sobre as importações ativas |
| E-mails mascarados | E-mails reais, conforme o perfil de acesso |
| Ações simuladas, guardadas em memória | Ações gravadas em banco, com autor e data |
| Tela "Fontes de dados" com importação simulada | Página "Arquivos", com upload real |
| Recorte com o texto do Base360 | Recorte com os códigos `confirmado` e `recortado` |
| Códigos de filtro internos do protótipo (`capacidade=sp`, `lacuna=sensibilidade`, `alerta=fora`, `status=Rascunho`) | Códigos da API, listados em `07-api.md` (`capacidade=sharepoint`, `lacuna=sem_sensibilidade`, `alerta=fora_inventario`, `status=Draft`) |
| Duas últimas etapas do funil sem o recorte no filtro | As duas últimas etapas filtram por `recorte=confirmado` mais uso ou consumo, para a lista bater com a barra |
| Tema visual genérico | Layout e componentes do portal |
| Filtro de status em português | A API recebe o valor do arquivo (`Available`, `Draft`, `Not activated`, `Sem cadastro`); a tela traduz |
