# 1. Contexto e escopo

## Problema

O grupo tem quase três mil agentes de IA registrados no tenant do Microsoft 365, criados por mais de setecentas pessoas no Agent Builder, no Copilot Studio e no SharePoint. Hoje a única forma de saber o que existe, quem cuida, o que é usado e quanto custa é cruzar à mão vários exports em CSV. Uma análise dos exports de 24/11/2026 mostrou que 65% dos agentes criados internamente não têm uso registrado, 23% não têm dono e três agentes concentram mais de 80% dos créditos faturados.

## Objetivo

Dar à Governança de TI uma aba no Portal de TI que:

- recebe os exports e mantém os dados em banco, sem planilhas intermediárias;
- mostra um retrato do parque de agentes, com gráficos que levam ao detalhe;
- lista os agentes com filtros e abre a ficha de cada um;
- aponta os casos que pedem ação e registra as ações tomadas.

## Usuários e perfis

| Perfil | O que faz |
|---|---|
| Leitura | Consulta visão geral, temas, lista, ficha e alertas |
| Governança | Tudo de Leitura, mais as ações na ficha (responsável, revisão, desativação) |
| Administração | Tudo de Governança, mais a página de upload (enviar, confirmar, ativar e cancelar importações) |

Os perfis devem ser mapeados para os papéis que o portal já tem. Se o portal não distinguir papéis, a primeira versão pode exigir apenas usuário autenticado na leitura e um papel administrativo no upload; registrar a escolha em `PLANO_DE_REUSO.md`.

## Dentro do escopo

- Página de upload com detecção do tipo de arquivo, validação, confirmação e histórico.
- Armazenamento do original no blob storage e carga em tabelas do Postgres.
- Visão geral com seis indicadores e onze gráficos clicáveis.
- Quatro páginas de tema: origem e crescimento, classificação, adoção e consumo.
- Lista do inventário com busca, filtros, ordenação, paginação e exportação em CSV.
- Ficha do item com identificação, responsável, uso, consumo, acessos, classificação, descrição e histórico.
- Página de alertas de governança.
- Três ações: atribuir responsável, pedir revisão ao dono e marcar para desativação.

## Fora do escopo desta entrega

- Integração direta com as APIs da Microsoft. A entrada é por arquivo.
- Inventário de robôs (RPA). Os exports atuais não trazem essa informação; fluxos do Power Automate aparecem só quando consomem créditos de IA. A página de upload deve deixar espaço para um décimo tipo de arquivo no futuro.
- Desligar, editar ou excluir agentes no tenant. Marcar para desativação é um registro no portal.
- Envio de e-mail pelo portal, a não ser que o portal já tenha um serviço de notificação. Sem ele, pedir revisão apenas registra o evento.
- Classificar agentes por categoria. A classificação vem do arquivo do painel Base360; quando ele não for enviado, os gráficos de categoria ficam vazios.
- Comparação entre datas (tendência). O modelo guarda importações anteriores, mas as telas mostram só a importação ativa de cada tipo.

## Glossário

| Termo | Significado |
|---|---|
| Item | Uma linha do inventário: um agente ou um fluxo |
| Agente | Assistente de IA registrado no tenant ou visto nos relatórios de consumo e uso |
| Fluxo | Fluxo do Power Automate que aparece no relatório de consumo de créditos |
| Origem | `tenant` (criado por usuário do tenant), `catalogo` (da Microsoft ou de terceiros) ou `fora_inventario` (só aparece nos relatórios) |
| Plataforma | Onde o agente foi criado: Agent Builder, Copilot Studio, SharePoint, catálogo |
| Recorte | `confirmado` ou `recortado`, segundo o critério C do painel Base360: confirmado é o agente com evidência de ambiente do tenant e de criação interna |
| Alerta | Regra de governança que marca um item (por exemplo, sem dono) |
| Lacuna | Falha de cadastro medida no gráfico de lacunas; parte delas também é alerta |
| Créditos | Unidade de consumo do Copilot Studio; faturados são cobrados, não faturados são consumidos sem cobrança |
| Importação | Um arquivo enviado, com seu estado e seus dados |
| Importação ativa | A importação de um tipo de arquivo que alimenta as telas; há no máximo uma por tipo |
| Data de referência | Dia em que o export foi tirado; é a base dos cálculos de idade e de tempo sem uso |

## Premissas

1. Os exports chegam nos formatos descritos em `03-arquivos-de-entrada.md`. O idioma do cabeçalho depende de quem exporta; os relatórios de agentes declarativos vieram em português e os demais em inglês.
2. Cada tipo de arquivo é independente. O inventário funciona só com o arquivo de inventário; os outros enriquecem.
3. Os volumes são pequenos: o maior CSV real tem 11 MB e 2.997 linhas, e o HTML de classificação tem 19 MB. A leitura cabe em uma tarefa em segundo plano simples.
4. Os cálculos de tempo usam a data de referência da importação ativa do inventário, não a data do dia.
5. Dados de governança criados no portal (responsável atribuído, marcação, histórico) sobrevivem a novas importações.

## Dados pessoais e conteúdo sensível

- Os arquivos trazem e-mails corporativos de donos e usuários, nomes de exibição e consumo por pessoa. O acesso deve seguir os perfis acima.
- A coluna de instruções guarda o prompt de cada agente, que pode citar processos e regras internas. A API de lista nunca devolve esse texto; a ficha devolve só a indicação de que ele existe (ver pendência P4).
- Alguns ambientes do Power Platform têm o nome de uma pessoa, porque são ambientes pessoais de desenvolvedor. Tratar o nome do ambiente como dado pessoal nas telas abertas ao perfil Leitura.
- Logs não devem conter e-mails, nomes ou conteúdo de linhas; usar identificadores de importação e contagens.
