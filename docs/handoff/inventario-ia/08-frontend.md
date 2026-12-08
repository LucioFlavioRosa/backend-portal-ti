# 8. Frontend

A aba usa o layout, o roteamento, o cliente de API e os componentes do portal. Este documento diz o que cada página precisa; o como é o do portal. O comportamento esperado está no protótipo e em `02-telas-e-comportamento.md`.

## Rotas

Os caminhos são uma sugestão; siga o padrão de rotas do portal.

| Rota | Página | Menu marcado |
|---|---|---|
| `/inventario-ia` | Visão geral | Visão geral |
| `/inventario-ia/origem` | Tema: origem e crescimento | Visão geral |
| `/inventario-ia/classificacao` | Tema: classificação | Visão geral |
| `/inventario-ia/adocao` | Tema: adoção | Visão geral |
| `/inventario-ia/consumo` | Tema: consumo. Aceita `?tipo=...&valor=...` (tipo `dia`, `modelo` ou `recurso`) para abrir o quadro de detalhe | Visão geral |
| `/inventario-ia/itens` | Lista do inventário. Os filtros ficam na query string | Inventário |
| `/inventario-ia/itens/:chave` | Ficha do item | Inventário |
| `/inventario-ia/alertas` | Alertas | Alertas |
| `/inventario-ia/arquivos` | Upload e histórico | Arquivos |

A entrada **Arquivos** só aparece para o perfil Administração. Os botões de ação da ficha só aparecem para Governança.

## Filtros na URL

A lista lê e grava os filtros na query string, com os mesmos nomes dos parâmetros de `GET /itens` (`q`, `tipo`, `origem`, `plataforma`, `status`, `empresa`, `uso`, `consumo`, `alerta`, `lacuna`, `capacidade`, `categoria`, `recorte`, `mes`, `ordenar`, `direcao`, `pagina`). Consequências:

- os gráficos navegam para a lista montando essa query string, sem estado compartilhado;
- voltar da ficha devolve a lista como estava;
- um link copiado abre a mesma seleção.

Mudar qualquer filtro ou a ordenação volta para a página 1. A busca por texto espera uma pausa na digitação antes de consultar.

## O que reaproveitar e o que criar

Procure primeiro no portal. A coluna "Se não existir" vale apenas quando não houver equivalente.

| Necessidade | Onde aparece | Se não existir |
|---|---|---|
| Moldura da aba, título e menu secundário | Todas as páginas | Seguir o padrão de outra aba com subpáginas |
| Cartão de indicador (rótulo, valor, nota, atalho opcional) | Visão geral, temas | Componente simples; valor grande, nota pequena |
| Tabela com cabeçalho ordenável | Lista, temas, histórico de importações | Tabela HTML semântica com `aria-sort` |
| Paginação | Lista, histórico | Anterior e próxima, com "página x de y" |
| Campo de busca e caixas de seleção | Lista | Controles nativos com rótulo visível |
| Etiqueta removível de filtro | Lista | Botão com o texto do filtro e "remover" no nome acessível |
| Selo de status e de severidade | Lista, ficha, alertas, arquivos | Texto com cor de fundo; nunca só a cor |
| Diálogo modal | Atribuir responsável, confirmar desativação, avisos de importação | Diálogo com foco preso e fechamento por Esc |
| Aviso temporário (toast) | Depois de ações e de envios | Região `aria-live` |
| Área de upload com arrastar e soltar | Arquivos | `input type="file" multiple` com área de soltar |
| Indicador de carregamento e estado vazio | Todas | Padrão do portal |
| Gráficos | Visão geral, temas | Ver abaixo |

## Gráficos

São três formas, usadas onze vezes na visão geral:

| Forma | Onde |
|---|---|
| Barras horizontais simples | Etapas do recorte, lacunas, capacidades, agentes declarativos, empresas |
| Barras horizontais empilhadas | Plataforma e status, categorias por eixo, créditos por modelo, créditos por recurso |
| Barras verticais empilhadas | Criados por mês, créditos por dia |

Use a biblioteca de gráficos que o portal já tem. Se não houver nenhuma, proponha uma opção e espere aprovação; barras simples também podem ser feitas em SVG ou HTML sem biblioteca.

Requisitos, qualquer que seja a biblioteca:

- **Clique na barra** leva ao destino da tabela de `02-telas-e-comportamento.md`. Nas linhas de plataformas, funil, categorias, lacunas, capacidades e empresas, a API devolve o campo `filtro`, com os parâmetros da lista; use-o em vez de repetir a regra no frontend.
- **Teclado**: cada barra clicável é alcançável por Tab e ativada por Enter ou Espaço, com nome acessível que diz o rótulo e o valor ("Copilot Studio, 472 agentes, abrir lista"). No gráfico por dia, com muitas barras, a alternativa de teclado é a caixa de seleção dos dias de maior consumo.
- **Rótulos**: valor ao lado da barra horizontal; nos gráficos empilhados, total à direita e legenda acima. Eixos com números abreviados (`50 mil`, `1,2 mi`).
- **Dica ao passar o mouse** com o valor exato e, nos empilhados, a parte de cada série.
- **Cores** da paleta do portal. As séries precisam se distinguir sem depender só da cor: legenda com texto e, se possível, ordem fixa das séries.
- **Sem dados**: o quadro mostra qual arquivo falta, em vez de um gráfico vazio.
- **Altura reservada** enquanto carrega.

Ordem das séries:

- Plataforma e status: disponíveis, rascunhos, não ativados.
- Criados por mês: uma série por plataforma, na ordem do total.
- Categorias: Eficiência em Processos, Assistente Pessoal, Produtos Inteligentes.
- Créditos por dia: pré-pago, pay-as-you-go.
- Créditos por modelo e por recurso: faturados, não faturados.

## Indicadores de cada página

Todos vêm do objeto `indicadores` da API.

| Página | Indicadores |
|---|---|
| Visão geral | Registros no inventário (nota: quantos são de catálogo); criados por usuários do tenant (nota: donos distintos); com uso registrado em % (nota: quantidade e usados em 30 dias); sem dono (nota: % dos criados no tenant); usuários ativos em 30 dias (nota: sessões e % de um único usuário); créditos faturados em 180 dias (nota: não faturados) |
| Origem e crescimento | Registros no inventário; criados no ano da data de referência; em rascunho (atalho `status=Draft&origem=tenant`); donos distintos |
| Classificação | Itens consolidados; confirmados pelo critério C; recortados; fora do inventário (atalho `alerta=fora_inventario`) |
| Adoção | Usuários ativos em 30 dias; % das sessões de um único usuário; agentes declarativos ativos (nota: respostas); declarativos com um único usuário |
| Consumo | Créditos faturados (nota: % nos três maiores; atalho `alerta=consumo_alto`); créditos não faturados; itens com cobrança (nota: itens com consumo); maior dia em % |

## Textos e formatos

- Interface em português do Brasil.
- Inteiros com ponto de milhar (`2.997`). Créditos com uma casa decimal (`211.367,6`) ou abreviados em cartões (`211,4 mil`, `1,9 mi`). Percentuais com uma casa e vírgula (`34,8%`).
- Datas como `24/11/2026`; meses como `nov/26`; tempo sem uso como "há 37 dias".
- Valores nulos aparecem como "—", nunca como zero.

Traduções de valores que a API devolve como vêm do arquivo:

| Campo | Valor | Texto na tela |
|---|---|---|
| `status` | `Available` | Disponível |
| | `Draft` | Rascunho |
| | `Not activated` | Não ativado |
| | `Sem cadastro` | Sem cadastro |
| `origem` | `tenant` | Criado no tenant |
| | `catalogo` | Catálogo |
| | `fora_inventario` | Fora do inventário |
| `recorte` | `confirmado` | Confirmado pelo critério C |
| | `recortado` | Recortado |
| severidade | `alta`, `media`, `baixa` | Alta, Média, Baixa |
| estado da importação | `recebido`, `validando` | Recebido, Validando |
| | `aguardando_confirmacao` | Aguardando confirmação |
| | `processando`, `concluido` | Processando, Concluído |
| | `rejeitado`, `cancelado`, `falhou` | Rejeitado, Cancelado, Falhou |

Os nomes das plataformas ficam como vêm do arquivo.

## Página Arquivos

- A lista de tipos vem de `GET /importacoes/tipos`, que também devolve a assinatura de cabeçalho de cada tipo.
- Ao selecionar arquivos, o navegador lê só o começo de cada CSV, compara o cabeçalho com as assinaturas e mostra o tipo provável. Arquivos `.html` são tratados como classificação. Isso é uma conveniência; **quem decide o tipo é o servidor**.
- A data de referência sugerida é a data no nome do arquivo (`AAAA-MM-DD`), senão a data de hoje. A pessoa pode alterar.
- Cada arquivo é enviado em uma requisição própria, para que o progresso e o erro sejam por arquivo.
- Depois do envio, cada cartão consulta `GET /importacoes/{id}` a cada poucos segundos até um estado final, e para de consultar quando a página é fechada.
- Em `aguardando_confirmacao`, o cartão lista os avisos com `exige_confirmacao` e oferece **Importar assim mesmo** e **Cancelar**.
- Ao concluir uma importação, invalide os dados em cache das outras páginas.

## Acessibilidade

- Tudo o que se faz com o mouse se faz com o teclado, com foco visível.
- Ao trocar de página, o foco vai para o título principal. Ao abrir o quadro de detalhe do consumo a partir de um clique, o foco vai para o quadro.
- Depois de uma ação na ficha, o foco volta ao botão que a disparou, e o resultado é anunciado em região `aria-live`.
- A contagem de resultados da lista é anunciada quando muda.
- Diálogos prendem o foco, fecham com Esc e devolvem o foco ao elemento de origem.
- Erros de formulário aparecem junto do campo e ligados a ele por `aria-describedby`.
- Contraste mínimo de 4,5:1 para texto. Status e severidade sempre com texto, não só cor.
- Tabelas com `caption` ou título associado, cabeçalhos com `scope`.

## Testes de frontend

Com as ferramentas de teste que o portal já usa:

- formatação de números, créditos, percentuais e datas;
- ida e volta entre filtros e query string;
- destino de clique de cada gráfico (tabela de `02-telas-e-comportamento.md`);
- lista: estados de carregando, vazio e erro; ordenação volta para a página 1; etiquetas removíveis;
- ficha: ações visíveis conforme o perfil; pedir revisão sem responsável mostra o erro; marcar e desfazer desativação;
- arquivos: detecção do tipo pelo cabeçalho com os arquivos de `fixtures/`; fluxo de confirmação; rejeição.
