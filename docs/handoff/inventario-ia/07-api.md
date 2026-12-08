# 7. API

O contrato formal está em `contrato/openapi.yaml`. Este documento resume os endpoints e as convenções. O prefixo `/inventario-ia` é uma sugestão; siga o prefixo, o versionamento, a autenticação, o formato de erro e a paginação que o portal já usa. Se o padrão do portal divergir do contrato em algum desses pontos, vale o padrão do portal, e o contrato deve ser ajustado.

## Convenções

- JSON em UTF-8. Datas em `AAAA-MM-DD`; data e hora em ISO 8601 com fuso.
- Nomes de campo em `snake_case`, como no contrato.
- Números sem formatação; o frontend formata em português.
- Paginação: `pagina` (a partir de 1) e `tamanho` (padrão 10, máximo 100). Resposta com `itens`, `total`, `pagina`, `tamanho`.
- Erros: `{ "codigo": "...", "mensagem": "..." }`, com `detalhes` opcional. Códigos HTTP: 400 parâmetro inválido, 401, 403, 404, 409 conflito de estado, 413 arquivo grande demais, 422 validação.
- Todos os endpoints exigem usuário autenticado. O perfil mínimo está na tabela.

## Leitura

| Método e caminho | Perfil | Para quê |
|---|---|---|
| `GET /inventario-ia/painel` | Leitura | Visão geral: data de referência, indicadores, dados dos onze gráficos e situação das fontes |
| `GET /inventario-ia/painel/temas/{tema}` | Leitura | Página de tema: `origem`, `classificacao`, `adocao`, `consumo` |
| `GET /inventario-ia/consumo/detalhe` | Leitura | Quadro de detalhe: `tipo=dia&valor=AAAA-MM-DD`, `tipo=modelo&valor=...` ou `tipo=recurso&valor=...` |
| `GET /inventario-ia/itens` | Leitura | Lista paginada com filtros e ordenação |
| `GET /inventario-ia/itens/filtros` | Leitura | Opções das caixas de seleção |
| `GET /inventario-ia/itens/exportacao` | Leitura | CSV dos itens do filtro atual |
| `GET /inventario-ia/itens/{chave}` | Leitura | Ficha do item, com alertas e histórico |
| `GET /inventario-ia/alertas` | Leitura | Regras de alerta com totais |

### Filtros de `GET /itens`

| Parâmetro | Valores |
|---|---|
| `q` | Trecho do nome ou da chave |
| `tipo` | `Agente`, `Fluxo` |
| `origem` | `tenant`, `catalogo`, `fora_inventario`; aceita vários separados por vírgula |
| `plataforma` | Valor de `plataforma` em `vw_item` |
| `status` | `Available`, `Draft`, `Not activated`, `Sem cadastro` |
| `empresa` | Domínio de e-mail |
| `uso` | `com`, `sem` |
| `consumo` | `com` |
| `alerta` | `sem_dono`, `sp_sem_dono`, `consumo_alto`, `sem_uso`, `parado_90d`, `fora_inventario`, `sem_descricao`, `desativacao` |
| `lacuna` | `sem_sensibilidade`, `sem_uso_antigo`, `nome_repetido`, `sem_instrucoes` |
| `capacidade` | `codigo`, `imagens`, `sharepoint`, `arquivos`, `acoes` |
| `categoria` | Texto da categoria |
| `recorte` | `confirmado`, `recortado` |
| `mes` | `AAAA-MM` de criação, em UTC |
| `ordenar`, `direcao` | `nome`, `ultimo_uso`, `usuarios_ativos`, `creditos_faturados`, `total_sessoes`; `asc` ou `desc` |

Os filtros se combinam com E. Valores nulos de data vão para o fim em qualquer direção de ordenação. A condição de cada filtro sobre `vw_item` está escrita no bloco `@inventario_lista` de `banco/consultas.sql`.

### Sem inventário carregado

Sem importação ativa do inventário, `GET /painel` devolve `data_referencia` nula, indicadores nulos e listas vazias, e `GET /itens` devolve lista vazia, mesmo que haja relatórios de uso ou de consumo carregados. Sem o inventário, todos os itens desses relatórios apareceriam como fora do inventário, o que não informa nada. `fontes` continua mostrando a situação de cada tipo, para a tela orientar o envio.

Nas linhas de plataformas, funil, categorias, lacunas, capacidades e empresas, o campo `filtro` traz os parâmetros de `GET /itens` que reproduzem a barra; o frontend navega com eles.

## Governança

| Método e caminho | Perfil | Para quê |
|---|---|---|
| `PUT /inventario-ia/itens/{chave}/responsavel` | Governança | Define o responsável: `{ "email": "...", "observacao": "..." }` |
| `POST /inventario-ia/itens/{chave}/revisoes` | Governança | Registra pedido de revisão; 409 se o item não tem responsável |
| `PUT /inventario-ia/itens/{chave}/desativacao` | Governança | Marca ou desfaz: `{ "marcado": true }` |

Cada ação grava em `agente_governanca` quando muda estado e sempre acrescenta um registro em `agente_evento` com o usuário autenticado como autor. A resposta devolve a ficha atualizada.

## Importações

| Método e caminho | Perfil | Para quê |
|---|---|---|
| `GET /inventario-ia/importacoes/tipos` | Administração | Os nove tipos, com descrição, assinatura de cabeçalho, situação e importação ativa |
| `POST /inventario-ia/importacoes` | Administração | Envia um arquivo (`multipart/form-data`: `arquivo`, `data_referencia` e `tipo_arquivo` opcionais); responde 202 com a importação criada. A tela envia os arquivos selecionados em requisições separadas |
| `GET /inventario-ia/importacoes` | Administração | Histórico paginado, com filtro por tipo e estado |
| `GET /inventario-ia/importacoes/{id}` | Administração | Estado, contagens, avisos e erros de uma importação |
| `POST /inventario-ia/importacoes/{id}/confirmacao` | Administração | Segue com uma importação em `aguardando_confirmacao` |
| `POST /inventario-ia/importacoes/{id}/cancelamento` | Administração | Cancela uma importação em `aguardando_confirmacao` |
| `POST /inventario-ia/importacoes/{id}/ativacao` | Administração | Reativa uma importação `concluido` |
| `GET /inventario-ia/importacoes/{id}/arquivo` | Administração | Baixa o original do blob |

A tela acompanha uma importação consultando `GET /importacoes/{id}` a cada poucos segundos até um estado final. Se o portal já tem canal de eventos (WebSocket, SSE), ele pode substituir a consulta periódica.

## Códigos de erro e de aviso

| Código de erro | HTTP | Quando |
|---|---|---|
| `parametro_invalido` | 400 | Filtro, ordenação ou paginação com valor não aceito |
| `nao_autenticado` | 401 | Sem sessão válida |
| `sem_permissao` | 403 | Perfil sem acesso à operação |
| `item_nao_encontrado`, `importacao_nao_encontrada` | 404 | Chave ou identificador inexistente |
| `item_sem_responsavel` | 409 | Pedido de revisão para item sem responsável |
| `estado_invalido` | 409 | Confirmar ou cancelar fora de `aguardando_confirmacao`; reativar fora de `concluido` |
| `importacao_em_andamento` | 409 | Já há uma importação do mesmo tipo em validação ou processamento |
| `arquivo_grande_demais` | 413 | Arquivo acima do limite |
| `extensao_invalida`, `email_invalido`, `data_invalida` | 422 | Validação de entrada |

Motivos de rejeição gravados na importação (estado `rejeitado`): `tipo_nao_reconhecido`, `tipo_divergente`, `arquivo_vazio`, `muitas_linhas_rejeitadas`, `bloco_json_ausente`.

| Código de aviso | Pede confirmação | Origem |
|---|---|---|
| `linhas_rejeitadas` | Sim | Há linhas rejeitadas, dentro do limite |
| `data_dia_mes_trocados` | Sim | Usuários ativos com data em `AAAA-DD-MM` |
| `arquivo_repetido` | Sim | Mesmo hash de uma importação concluída |
| `data_referencia_anterior` | Sim | Data de referência anterior à da importação ativa do tipo |
| `sensibilidade_vazia` | Não | Inventário sem nenhum rótulo de sensibilidade |
| `consumo_sem_usuario` | Não | Consumo por usuário com linhas sem usuário atribuído |

## Campos sensíveis

- `instrucoes` nunca sai em resposta nenhuma nesta versão; a ficha traz `tem_instrucoes`.
- E-mails de responsável aparecem na ficha e na exportação. Se o portal tiver regra de mascaramento por perfil, aplique-a aqui.
- `environment_nome` de ambiente pessoal de desenvolvedor é o nome de uma pessoa; ver pendência P5.
