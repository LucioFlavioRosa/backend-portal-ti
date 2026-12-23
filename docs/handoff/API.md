# API

Tudo sob `/api`. JSON em `snake_case`. Datas ISO.

> **O front já existe.** Antes de implementar uma etapa, abra o cliente HTTP do
> front (as chamadas que ele faz, e os campos que ele lê) e **reconcilie** com
> esta tabela. Onde o front já decidiu um nome ou uma forma razoável, siga o
> front e atualize este arquivo no mesmo PR. Onde o front espera algo que viola
> uma regra (por exemplo, `PATCH` de natureza), a regra vence e a diferença vai
> para `PENDENCIAS.md`.

**Erros:**

| Status | Erro | Quando |
|---|---|---|
| 401 | `SessaoAusente` | sem sessão |
| 403 | `NaoAutorizado` | sem permissão |
| 404 | `NaoEncontrado` | não existe ou fora do alcance. Sempre "Registro não encontrado.", sem eco do id |
| 409 | `Conflito` | o estado recusa: duplicado, versão desatualizada, selo bloqueado, pedido pendente |
| 422 | `RegraViolada` | o pedido está errado |

O corpo de erro é `{"detalhe": "<frase>", "campo": "<opcional>", "referencia": "<código para o suporte>"}`. O 409 pode trazer campos a mais para a tela agir (o do nome repetido traz `ativo_existente`).

**Validação do corpo, da query e do caminho (rodada de correções, 13/12/2026):** 422 com `campo` = o caminho com pontos e uma frase que diz o campo e o que fazer, sem termo técnico. O campo sai pelo nome, sem o `_id` e com espaço no lugar do `_` (`torre_id` vira “torre”):

| Caso | `detalhe` |
|---|---|
| e-mail (`email` ou `*_email`) inválido | "Confira o e-mail: use o formato nome@empresa.com." |
| campo ausente | "Preencha o campo “nome”." |
| texto curto ou longo demais | "Confira o campo “nome”: use pelo menos 2 caracteres." / "…: use no máximo 200 caracteres." |
| validador do esquema com frase própria | a frase do validador |
| qualquer outro (tipo, formato, opção) | "Confira o campo “torre”." |
| sem campo | "Confira os dados enviados." |

Entrada recusada antes da rota, em qualquer rota (teste adversarial de 03/12/2026):

- **Caractere inválido** (nulo `\u0000` ou surrogate solto, como `\ud800`) no caminho, na
  query ou em qualquer texto ou chave do corpo JSON, em qualquer codificação que o JSON aceita: 422 "O texto contém um caractere inválido.", com `campo` = o parâmetro da query ou o
  caminho no corpo com pontos (`funcoes.0`); nulo quando está no caminho da URL. Vem antes da
  autenticação e do CSRF: o pedido com caractere inválido recebe 422 mesmo sem sessão.
- **JSON malformado:** 422 "O corpo do pedido não é um JSON válido.", com `campo` nulo.
- **`pagina`** (`/api/ativos` e `/detalhes-da-varredura/objetos`) vai de 1 a 100.000; fora
  disso é 422 com `campo` = `pagina`.

**Escrita** exige `X-CSRF-Token`. `PATCH` exige `versao` no corpo.

A coluna "Quem" usa os perfis de `PERFIS-E-PERMISSOES.md`: `le` = qualquer perfil
(`le_inventario`, o comum já tem); uma bandeira = só o superusuário (é ele quem tem as
outras); **edição** = superusuário ou o Owner **daquele** ativo (a conta com o perfil Owner
cuja pessoa está em `owner_id`; os responsáveis não dão edição, P106); **owner** =
superusuário ou perfil Owner (bandeira `registra_ativo`). A
escrita sempre confere no servidor; se a permissão não puder ser calculada, nega.

## Plataforma (reaproveitado)

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/saude` | público | `{"situacao":"ok","ambiente":…}`. É a sonda da infra |
| GET | `/api/auth/login` | público | começa o OIDC |
| GET | `/api/auth/callback` | público | volta do Entra e cria a sessão. Recusa vira 303 para `/?erro=<código>` (abaixo) |
| POST | `/api/auth/logout` | público | encerra. Sem sessão responde 204; com sessão, confere o CSRF e invalida no servidor todo cookie da pessoa emitido até agora (`usuario.sessoes_validas_desde`, 0037) |
| GET | `/api/eu` | logado | `{id, nome, email, papel: {codigo, nome} ou null, bandeiras: {<bandeira>: bool}, escopo: {irrestrito, torres}, externo, acesso_expira_em, csrf, pessoa_id, perfis_pelo_entra}` |
| GET/PUT/PATCH | `/api/acessos…` | `administra_acessos` | como no back-reputacional. **GRP (`PERFIS_PELO_ENTRA=true`, PERFIS-E-PERMISSOES.md §8):** cada linha de `GET /api/acessos` traz `pode_editar_perfil` (sempre verdadeiro com o modo desligado; falso ligado), e o `PUT /api/acessos/{id}` que muda, dá ou tira o perfil é 409 "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."; escopo e `PATCH .../situacao` seguem. O callback (`GET /api/auth/callback`) aplica o perfil do maior grupo do token a cada login, e sem grupo recusa com `sem_grupo_do_portal`. Quando o perfil muda, o cookie anterior da conta é 401. No `PUT /api/acessos/{id}`, mais de 50 `torres` é 422 "Escolha até 50 torres." (P78). **OWN-1:** `GET /api/acessos/papeis` traz o perfil `owner` ("Owner", 0047) e o `PUT` o aceita em `papel`; dar um perfil com `edita_ficha_propria` (Owner ou Superusuário) liga a conta a uma pessoa (a do mesmo e-mail, sem diferença de caixa, ou uma nova), para ela entrar na lista de Owners; e-mail numa pessoa ligada a outra conta é 409. O login (`GET /api/auth/callback`) faz o mesmo para a conta em vigor que pode ser Owner, e com o e-mail de outra conta segue sem pessoa |
| GET | `/api/acessos/sugestoes-de-owner` | `administra_acessos` | **OWN-1 (P106):** "Quem pode virar Owner". `[{usuario_id, nome, email, perfil, ativos: [{id, nome, como}]}]`: contas ativas e com o acesso em vigor (sem `acesso_expira_em` passado) cuja pessoa é responsável técnica, de negócio ou está no campo Owner de algum ativo e que não têm perfil ativo com `edita_ficha_propria` (nem Owner nem Superusuário). Cada conta aparece uma vez. `perfil` é o código do perfil de hoje (nulo sem perfil). `como` é `owner_sem_perfil`, `tecnico` ou `negocio`; um ativo aparece uma vez por conta, com o primeiro nessa ordem. Vale automaticamente (decisão de 13/12/2026): dar o perfil Owner, ou o login que liga a conta à pessoa do mesmo e-mail, já faz a conta editar os ativos `owner_sem_perfil`; "Tornar Owner destes ativos" serve aos `tecnico` e `negocio`. Contas por nome; ativos por nome. Outro perfil: 403 "Seu perfil não administra acessos." |
| PUT | `/api/acessos/{id}/ativos-do-owner` | `administra_acessos` | **OWN-1:** `{ativo_ids: [uuid]}` (1 a 500; repetidos contam uma vez) → 204. Grava em cada ativo `owner_id` = a pessoa ligada à conta (a do mesmo e-mail, ou uma nova), sobe a `versao` e grava o evento `owner_atribuido` ("<pessoa> passou a ser o Owner do ativo, por <quem>."); o ativo que já é dela fica como está, sem evento. Trocar um Owner que existia quebra o selo ("Owner alterado"). Conta inexistente: 404 "Usuário não encontrado."; ativo inexistente: 404 "Registro não encontrado." e nada grava; conta desativada, com o acesso vencido ou sem perfil ativo Owner/Superusuário: 422 "Esta conta ainda não tem o perfil Owner. Dê o perfil Owner antes de torná-la Owner de ativos.". Sem versão otimista (decisão de 13/12/2026): os superusuários são poucos, e cada troca fica no histórico |
| GET | `/api/acessos/diretorio?q=` | `administra_acessos` | membros do grupo do Entra ID que ainda não entram no portal: `[{oid, nome, email, pessoa_id, usuario_id, tem_acesso}]`. 503 com a frase se o grupo não estiver configurado (`ENTRA_GRUPO_ID`) ou a Graph não responder |
| POST | `/api/acessos/do-diretorio` | `administra_acessos` | `{oid}`: cria o usuário de quem é do grupo e ainda não entrou, sem papel, e devolve `{usuario_id}` (201) para seguir com `PUT /api/acessos/{id}`. O primeiro login o acha pelo `oid`. 404 se o `oid` não for do grupo; 409 se o e-mail já for de outra conta |
| GET | `/api/diretorio/membros?q=` | `administra_dicionarios` | os mesmos membros, todos, para o cadastro de pessoas |
| POST | `/api/organizacao/pessoas/do-diretorio` | `administra_dicionarios` | `{oids}` (nulo: todos): cadastra como pessoa quem ainda não está, pelo e-mail, e liga ao usuário que já existir. Devolve `{novas, ja_havia}` (201). 404 se algum `oid` não for do grupo |

**Códigos de `/?erro=`.** A URL leva só o código, e o front mantém a frase de cada um, para
um link forjado não mostrar texto qualquer como se fosse do portal. Código desconhecido vira
uma frase genérica. Código novo entra no back, aqui e no front, no mesmo par de PRs. Com o
SSO desligado, `/api/auth/login` volta para `/?erro=sso_indisponivel`; `/api/auth/callback`
responde 503, porque ninguém deveria chegar a ele.

| Código | Quando |
|---|---|
| `pedido_expirado` | o pedido de login venceu ou o cookie dele não veio |
| `provedor_recusou` | o Entra ID recusou ou a pessoa cancelou |
| `pedido_invalido` | sem `code` ou com `state` divergente |
| `login_nao_concluido` | a validação do token falhou; o motivo fica só no log |
| `sso_indisponivel` | o SSO ainda não foi configurado neste ambiente |
| `email_em_conflito` | o e-mail já está ligado a outro identificador do provedor |
| `conta_desativada` | a conta foi desativada |
| `acesso_nao_liberado` | a conta não tem papel |
| `sem_grupo_do_portal` | `PERFIS_PELO_ENTRA` ligado e o token não trouxe nenhum dos três grupos (ou trouxe grupos demais, sem a lista); a frase manda pedir ao TI |
| `acesso_expirado` | o prazo do acesso venceu |

## Vocabulário

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/dicionarios` | `le` | todos os dicionários numa chamada: naturezas, gestões, camadas, hospedagens, situações, criticidades (com descrição), tolerâncias, profundidades (com meses do selo), tipos de tecnologia, radar, glossário, e as listas `meios_de_integracao` e `frequencias` das ligações de dados (Rodada AL) |
| GET | `/api/perguntas` | `le` | o catálogo de perguntas cru, com camadas, níveis e variantes. Sem as retiradas e sem as restritas que o papel de quem pede não vê (refinamento de campos, PR 2). Cada pergunta traz `rotulo_do_complemento` e `opcoes_do_registro`: as opções que o modal de registro oferece, quando são menos que `opcoes` (a o2 tem 5 das 7; Rodada AL), ou nulo |
| GET | `/api/funcoes` | `le` | as funções de negócio, para escolher na Camada 1: `[{id, nome, bloco, grupo}]`, na ordem do mapa (o catálogo vivo, editado pelas rotas abaixo). O mapa com os ativos é `GET /api/capabilities` |
| GET | `/api/funcoes/mapa` | `le` | **CA-410:** o Mapa de funções para a aba da Organização: `{divisoes: [{id, nome, area, ordem, versao, subdivisoes: [{id, divisao_id, grupo, nome, ordem, versao, n_ativos}]}]}`, na ordem. `n_ativos` conta os ativos distintos ligados por "Para que serve" ou pelo impacto, desativados inclusive |
| POST | `/api/funcoes/divisoes` | `administra_dicionarios` | **CA-411:** `{nome}` cadastra a divisão no fim (201). `id` = código do nome (`-2`, `-3` se já usado), `area` = o próprio id (o mapa visual põe a área desconhecida no fim, em largura cheia). Nome repetido (sem caixa nem acento) é 409 |
| PUT | `/api/funcoes/divisoes/{id}` | `administra_dicionarios` | `{nome, versao}` renomeia; o id não muda. Versão desatualizada ou nome repetido é 409 |
| POST | `/api/funcoes/{nivel}/{id}/mover` | `administra_dicionarios` | `nivel` = `divisoes` ou `subdivisoes`. `{direcao}`: troca com a vizinha (a subdivisão, dentro da divisão) e devolve o mapa. Na ponta não muda nada |
| DELETE | `/api/funcoes/{nivel}/{id}` (`divisoes`) | `administra_dicionarios` | **CA-413:** exclui a divisão vazia (204). Com subdivisões é 409 `{detalhe, subdivisoes: N}` |
| POST | `/api/funcoes/subdivisoes` | `administra_dicionarios` | `{divisao_id, nome, grupo?}` cadastra no fim da divisão (201); `id` = `P` + próximo número de `funcao_numero_seq` (nunca o de uma excluída). Nome de qualquer outra subdivisão do mapa, de qualquer divisão, é 409 (sem diferenciar caixa, acento e espaços; o PUT só confere quando o nome muda); divisão que não existe é 422 |
| PUT | `/api/funcoes/subdivisoes/{id}` | `administra_dicionarios` | `{divisao_id, nome, grupo, versao}` renomeia, muda o grupo ou muda de divisão (entra no fim da outra). O id não muda, e os ativos ligados vão junto. Versão desatualizada ou nome repetido na divisão de destino é 409. Renomear faz a planilha aceitar só o nome novo |
| DELETE | `/api/funcoes/{nivel}/{id}` (`subdivisoes`) | `administra_dicionarios` | **CA-412:** exclui a subdivisão sem ativos (204). Com ativo ligado em qualquer das duas ligações é 409 `{detalhe, ativos: N}` |
| GET | `/api/funcoes/subdivisoes/{id}/ativos` | `administra_dicionarios` | os ativos ligados, por nome: `[{id, nome, situacao, para_que_serve, impacto}]` |
| POST | `/api/funcoes/subdivisoes/{id}/transferencias` | `administra_dicionarios` | **CA-412:** `{ativo_id, destino_id}` passa o ativo da subdivisão `{id}` para o destino nas duas ligações (quem já tem o destino só perde a origem; o grau do impacto fica). O ativo ganha `versao` + 1, a trilha grava `funcao_id` de antes e de depois e o histórico ganha o evento `funcao_transferida`; `funcoes_confirmadas` e o selo não mudam. Devolve os ativos que restam na origem. Destino igual à origem ou inexistente é 422; ativo fora da origem, 409 |
| GET | `/api/organizacao` | `le` | `{lider: {nome, cargo, versao} ou null, torres: [{id, nome, lider, ativo, ordem, business_partners, versao, n2: [{id, torre_id, nome, owner, ordem, versao}], lideres: [{id, torre_id, nome, pessoa_id, ordem, versao}]}]}`. `lideres` traz só os líderes em vigor, e pode trazer mais de um na torre que já tinha vários (o sistema não escolhe: a tela mostra "Esta torre tem N líderes: escolha um." e a troca de líder resolve; a mesma pessoa pode aparecer em duas linhas); `nome` é o da pessoa (renomear a pessoa renomeia o líder) e `pessoa_id` só é nulo no líder antigo de nome ambíguo que a 0051 não ligou. `torres[].lider` é o nome do líder (os nomes unidos por " · " na torre que ainda tem mais de um) ou nulo; o texto antigo de `torre.lider` não aparece mais (P98). Torres e N2 na ordem do organograma; a torre dos BPs (`business_partners: true`, uma só, ou nenhuma) por último, e os `n2` dela são os BPs |
| PUT | `/api/organizacao/torres/{id}/lider` | `administra_dicionarios` | **CA-284 (rodada de correções):** `{pessoa_id, versao}` define o líder único da torre entre as pessoas do cadastro e devolve a torre (`TorreSaida`, com `versao` + 1 e `lideres` com 0 ou 1). O líder da pessoa é uma linha nova (ou a dela de antes, que volta a valer); os anteriores saem de `lideres` sem ser apagados, e cada ativo deles passa ao novo com `versao` + 1 e a troca na trilha, com o nome de antes no histórico. `pessoa_id` nulo tira o líder. `versao` é a da torre: desatualizada é 409. Tirar o líder de algum ativo é 409 "Este líder tem N sistema(s)…". Pessoa fora do cadastro é 422 "Escolha o líder entre as pessoas cadastradas."; a torre dos BPs também tem líder (CA-356); torre que não existe, 404 |
| POST | `/api/organizacao/{torres,n2,pessoas}` | `administra_dicionarios` | cadastra e devolve 201. A torre não recebe mais `lider` (o texto antigo, P98): o campo é ignorado, e o líder se define pela rota acima. O `id` de torre e N2 nasce do nome e não muda ao renomear. Nome ou e-mail repetido é 409. Torre e N2 novos entram no fim da fila; N2 na torre dos BPs é um BP |
| PUT | `/api/organizacao/{torres,n2,pessoas}/{id}` | `administra_dicionarios` | edita; o corpo leva `versao`, e versão desatualizada é 409. Torre inativa não recebe concessão nova. **CA-355:** a torre também aceita `business_partners: bool` (opcional; sem ele, a marca não muda): `true` marca a torre como a dos BPs e tira a marca de quem a tinha, `false` a tira, e nada migra nem se apaga. A torre que perde a marca ganha `versao` + 1. A torre marcada se renomeia e se remove (vazia) como as outras. A rota é `PUT`, a mesma que já edita a torre |
| GET | `/api/organizacao/torres/{id}/troca-da-torre-dos-bps` | `administra_dicionarios` | **CA-359:** a prévia, antes de a marca trocar: `{ativos_afetados, torre_atual: {id, nome} ou null}`. `torre_atual` é a torre que tem a marca hoje; `ativos_afetados` conta os ativos de qualquer torre (a da marca e a de destino inclusive, CA-362), não desativados, cujo BP de negócio aponta para item dela e que ficam sem resposta ao perdê-la. Sem torre marcada: `0` e `null`. Na torre que já tem a marca, é a prévia de tirá-la. Não grava. Torre que não existe é 404 |
| PUT | `/api/organizacao/lider` | `administra_dicionarios` | `{nome, cargo, versao}`: a caixa fixa do topo do organograma. `versao` 0 cadastra; desatualizada é 409 |
| POST | `/api/organizacao/lideres` | `administra_dicionarios` | `{torre_id, pessoa_id}` (`nome` é ignorado): cadastra o líder da torre que não tem nenhum (201, `LiderDaTorreSaida` com o nome da pessoa). Torre com líder em vigor é 422 "Esta torre já tem líder. Para trocar, use a troca de líder."; sem `pessoa_id` ou com pessoa fora do cadastro, 422 "Escolha o líder entre as pessoas cadastradas." (CA-284) |
| PUT | `/api/organizacao/lideres/{id}` | `administra_dicionarios` | `{nome, versao}`: renomeia só o líder legado sem pessoa; versão desatualizada é 409. Líder com pessoa é 422 "O nome do líder vem da pessoa: corrija o nome no cadastro de pessoas."; líder substituído, 422 "Este líder já foi substituído e fica só no histórico." (vale também para `mover` e `DELETE`) |
| POST | `/api/organizacao/lideres/{id}/mover` | `administra_dicionarios` | `{direcao}`: troca de lugar com o vizinho em vigor na torre; devolve a organização |
| DELETE | `/api/organizacao/lideres/{id}` | `administra_dicionarios` | retira o líder (204). Líder de algum ativo, de qualquer situação, é 409 "Este líder tem N sistema(s)…". A torre com líder não se remove (409, com a contagem). A torre cujo líder substituído está no histórico de algum ativo também não se apaga: 409 "Esta torre tem líderes no histórico dos sistemas: desative a torre em vez de apagá-la." |
| POST | `/api/organizacao/business-partners` | `administra_dicionarios` | `{nome, owner}`: **CA-360:** cadastra um BP, um item (`n2`) da torre marcada como dos BPs, e o devolve (201). Sem torre marcada é 409 "Marque primeiro a torre dos BPs…" (não cria torre). Nome repetido na torre é 409 |
| POST | `/api/organizacao/{torres,n2}/{id}/mover` | `administra_dicionarios` | `{direcao: "anterior" \| "seguinte"}`: troca de lugar com a vizinha (N2, dentro da torre). Na ponta não muda nada. Devolve a organização. A torre marcada como dos BPs fica por último e não se move (422) |
| DELETE | `/api/organizacao/{torres,n2}/{id}` | `administra_dicionarios` | remove a caixa vazia (204). Com sistema (de qualquer situação), N2 embaixo ou acesso concedido pela torre é 409, com a contagem. A torre dos BPs se remove como as outras, só vazia. Área e pessoa não se apagam |
| GET | `/api/pessoas?q=` | `le` | até 50 pessoas pelas palavras do nome ou do e-mail (todas, em qualquer ordem, sem acento nem caixa): `[{id, nome, email, tem_acesso, versao}]` |
| GET | `/api/pessoas/owners` | owner | **OWN-1 (P106), hoje só atalho:** o Owner vale com qualquer pessoa cadastrada ou digitada (use `GET /api/pessoas`, como no técnico); esta lista só sugere quem tem o perfil Owner. `[{pessoa_id, nome, email}]`: as pessoas ligadas a contas ativas, com o acesso em vigor e perfil ativo que tem `edita_ficha_propria` (Owner e Superusuário), por nome; `email` é o da conta. O comum: 403 "Registra ativo novo quem tem o perfil Owner…" |
| GET | `/api/organizacao/sugestoes-de-pessoa?q=` | owner | nomes para os campos de pessoa (estrutura, responsáveis e respostas): pessoas cadastradas e contas ativas com papel, pela mesma busca por palavras, até 20. `[{nome, email, origem: "pessoa"\|"acesso", pessoa_id}]`; `pessoa_id` só de quem está no cadastro; quem está nas duas (mesmo e-mail) vem como `pessoa`. Sem texto, lista vazia Cada sugestão traz `parece_varias_pessoas` (FN-2, C.3): o nome parece de mais de uma pessoa, e a tela avisa sem bloquear |

## Registro (o assistente de 6 passos)

O assistente é do front. O back oferece **pré-checagem** (sem gravar) e
**conclusão** (grava tudo numa transação).

O registro em fluxo único (`registro-unico/`, etapas RU-0 a RU-2) estende a conclusão com a
paisagem da Camada 1, as respostas das camadas 2 a 5 e as ligações de dados: o contrato está em
`registro-unico/03-contrato-da-api.md`, e as divergências com o que está aqui, na série `RU-P` de
`PENDENCIAS.md`. Os blocos, todos opcionais, entram no mesmo corpo do `POST /api/ativos`:

| Campo | Grava como | Erros |
|---|---|---|
| `n2_id`, `criticidade`, `tolerancia`, `cmdb_codigo`, `acesso_suporte_url`, `responsavel_negocio_id`, `responsavel_negocio_informado` | `PATCH /api/ativos/{id}/paisagem` | os da paisagem. `responsavel_negocio_informado` e `responsavel_tecnico_informado` (nome, e-mail opcional) valem para todo perfil e cadastram a pessoa se ela não existe (D20-rev); e-mail de formato inválido é 422 com `campo` |
| `respostas_da_ficha: [{pergunta_id, valor?, nao_sei?, complemento?}]` | `PUT /api/ativos/{id}/respostas/{pergunta_id}` com `versao = 0`, em ordem de `pergunta_id` | os da resposta: pergunta que não existe 404, restrita 403, dispensada ou fora das opções 422. Pergunta repetida 422 "A mesma pergunta foi respondida duas vezes…"; a `a3` 422, porque a plataforma vem em `ferramenta_id` (RU-P8) |
| `familia`, `natureza_declarada`, `lider_da_torre_id`, `owner_id`, `owner_informado`, `responsavel_tecnico_id`, `responsavel_tecnico_informado`, `bp_n2_id`, `bp_nao_se_aplica`, `responsavel_negocio_nao_se_aplica`, `acesso_canal`, `acesso_outro_canal`, `tecnologias_texto` (Rodada AL) | `PATCH /api/ativos/{id}/paisagem` | os da paisagem. O registro novo exige os dados da REGRAS §1.1 e recusa a falta com 422, antes de gravar |
| `ligacoes: [{sentido, destino_id? \| destino_externo?, fluxo?, meio?, frequencia?, mantido_por?, situacao?, observacao?, dados?}]` e `sem_dados` | `PUT /api/ativos/{id}/dependencias`, ligação `tipo = dados`: `envia` faz do ativo novo a origem, `recebe` o destino; com sistema externo, o ativo novo é a origem e o `sentido` vai em `sentido_externo` | os das dependências (ativo que não existe é 422, RU-P4). Até 50 ligações (RU-P2); ligação com ativo do inventário sem `recebe` nem `envia` é 422 "Diga se ele recebe dados do outro sistema ou envia dados para ele." |

Tudo numa transação: qualquer recusa desfaz o ativo inteiro, a pessoa nova inclusive. Sem os
blocos, a resposta é a de antes.

**"Não sei" nos campos (FN-1, REGRAS §6.4).** `campos_nao_sei: [código]` (até 20) diz os
campos que a pessoa respondeu com "Não sei", da lista fechada `familia`, `natureza_declarada`,
`fornecedor`, `torre`, `lider_da_torre`, `n2`, `responsavel_tecnico`, `bp`,
`responsavel_negocio`, `criticidade`, `tolerancia`, `funcoes`, `empresa_terceira`,
`acesso_canal`, `onde_roda`. Grava em `ativo.campos_nao_sei`, na ordem da lista; a ficha
mostra o campo com o estado `nao_sei` e a pendência "Não sei: <campo>". Código fora da lista,
repetido, ou de `nome`, `descricao`, `situacao`, `produto` e `owner` (D6) → 422 com o campo;
o valor e a marca do mesmo campo → 422 "Informe X ou marque Não sei, não os dois.". A gestão
em "Não sei" vai em `modelo_gestao = "ns"`: o ativo nasce na fila, sem gestão (D16). O técnico
é obrigatório, ou "Não sei" (D14).

**O 422 diz o campo (FN-1, C.2).** A recusa com campo sai `{detalhe, campo, referencia}`; o
registro com mais de uma falta sai também `faltas: [{campo, detalhe}]`, todas na ordem do
modal, e `detalhe`/`campo` são os da primeira. Os campos são os nomes da API sem `_id`
(`familia`, `torre`, `owner`, `responsavel_tecnico`, `modelo_gestao`, `campos_nao_sei`…). O
e-mail inválido do responsável digitado sai com `campo = responsavel_tecnico_informado.email`
(ou `responsavel_negocio_informado.email`), na pré-checagem e no envio. Recusa sem campo segue
`{detalhe, referencia}`.

`documentacao_link` (DOC-1, 13/12/2026, P103): o link da documentação, só com a i10 = "Sim"
em `respostas_da_ficha`. Grava a versão 1 (`link`) da documentação no mesmo savepoint. Com a
i10 diferente de "Sim" (Não, Não sei ou sem resposta) é 422 'O link da documentação só vale
com "Sim"…'; fora de http(s), acima de 2048 caracteres ou com usuário e senha é 422 "Informe o
link da documentação…". Vazio é o mesmo que ausente. O arquivo da documentação não vai no
registro: sobe depois, por `POST /api/ativos/{id}/documentacao/arquivo` com `versao_atual = 0`.

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| POST | `/api/registro/identificacao` | owner | `{nome, descricao, instancia_propria}` → `{ok, bloqueio?, avisos: {duplicado_parecido: [{id,nome,torre}], parece_tecnologia: [nomes], citado_sem_cadastro: [{nome, n_ativos}]}}`. `citado_sem_cadastro` (CA-427): os sistemas fora do inventário já citados em ligações declaradas com o nome igual (normalizado) ou parecido (o mesmo `%` de trigramas), agrupados como na tela "Ligações sem cadastro" (com as junções; o nome juntado já registrado, ou que nenhuma ligação cita mais, não leva ao grupo), o do nome igual primeiro e depois os mais citados, até 5. Nome acima de 200 ou descrição acima de 4000 caracteres é 422, com a mesma frase do `POST /api/ativos`. Nome de ativo descontinuado vem em `bloqueio` com a frase própria (abaixo) |
| POST | `/api/registro/funil` | owner | `{respostas_do_registro}` → `{possiveis: [natureza], total: 8, natureza?, porque?, descartadas_pela_ultima?: {pergunta, valor, naturezas}, falta?, confirmar?, desconhecidas: [texto], pede_produto_digital}`. `desconhecidas` lista todas as respostas "Não sei", na ordem da tela; `confirmar` é só a primeira pela regra (README de refinamento de campos, B4) |
| POST | `/api/registro/profundidade` | owner | `{triagem: [4], respostas_do_registro?, modelo_gestao?, hospedagens?, ferramenta_id?}` → `{profundidade, perguntas_previstas: {camada_1, intermediaria, profunda}, tempo_estimado, meses_do_selo, campos_da_camada_1, perguntas_obrigatorias}`. Os dois últimos são contados para o contexto mandado (README de refinamento de campos, PR 4): "Ficha intermediária: 6 campos e 5 perguntas". Desde a P89, `perguntas_previstas.intermediaria` e `.profunda` trazem o mesmo número (as perguntas da ficha, iguais em toda profundidade) e `meses_do_selo` é sempre 12; os campos ficam no contrato até a rodada 2 | |
| POST | `/api/registro/faltas` | owner | **FN-1:** o mesmo corpo do `POST /api/ativos` → `{faltas: [{campo, detalhe}]}`, vazia quando nada falta. Calcula com a mesma função do envio (`faltas_do_corpo`), sem gravar: o que ela devolve é o que o envio recusaria. Os erros de marca (código fora da lista, D6, valor e marca juntos) são 422, iguais aos do envio. A régua incompleta (`respostas_do_registro`) e o produto digital sem resposta (`produto`) entram na lista antes dos dados; a gestão desconhecida, como `modelo_gestao`. Nome, descrição, status e triagem seguem com o erro único e a `/identificacao` |
| POST | `/api/registro/divergencias` | owner | **P114 (14/12/2026):** a prévia das divergências na revisão do registro. `{triagem: [4, nula = sem resposta], criticidade?, tolerancia?, modelo_gestao?, hospedagens?, respostas_da_ficha?, ligacoes?, sem_dados?}`, com os nomes e formatos do `POST /api/ativos` → a mesma lista `divergencias` da ficha (`{id, camada, titulo, descricao, fontes, assinatura, opcoes_de_correcao}`), calculada pela mesma regra (§8) sobre o que o registro grava: gestão e hospedagem respondidas contam como confirmadas, a o2 é a única resposta lida, e os sistemas que trocam dados são os distintos das `ligacoes` (zero com `sem_dados`). Não entram a varredura, o uso medido nem a hospedagem herdada do sistema principal |
| GET | `/api/registro/limites` | owner | **F54:** `{tamanho_maximo_da_evidencia, tamanho_maximo_da_planilha}`, em bytes, os mesmos da ficha (`BLOB_TAMANHO_MAXIMO` e `BLOB_TAMANHO_MAXIMO_DA_PLANILHA`): o registro confere o arquivo da documentação antes de enviar |
| POST | `/api/ativos` | owner | **conclui o registro.** Quem tem o perfil Owner vira o Owner do ativo; o superusuário escolhe o Owner (abaixo, OWN-1). Nome acima de 200 ou descrição acima de 4000 caracteres é 422 ("O nome pode ter até 200 caracteres.", "O que ele faz pode ter até 4000 caracteres."). Nome repetido é 409: "Já existe um ativo com este nome. Abra a ficha existente…" ou, se o ativo do nome foi descontinuado, "Este nome é de um ativo descontinuado, que não volta a ficar ativo. Diferencie o nome do novo (ex.: unidade, ambiente ou ano)." O 409 traz `ativo_existente: {id, nome}`, para a tela ligar à ficha (rodada de correções) O corpo e a resposta estão abaixo |

Corpo do `POST /api/ativos`:

```json
{ "nome": "…", "descricao": "…", "instancia_propria": false,
  "respostas_do_registro": {"campo":"nao","dentro":"nao","uso":"a","quem":"area","fornecedor":""},
  "modelo_gestao": "compartilhada", "produto": {"produto":"nao"}, "situacao": "em-uso",
  "triagem": ["sim","nao","nao_sei","nao"], "torre_id": "<opcional>", "funcoes": ["P001"],
  "hospedagens": ["azure"], "ferramenta_id": "<opcional>", "sistemas_que_usam": [] }
```

Herda se vazia (24/11/2026, REGRAS §6.1.1): no módulo e na extensão, a pergunta herdável
traz `herda_se_vazia: true` e aceita resposta própria (antes, 422 ou dispensa). Em branco,
`resposta` é a do pai e vêm `herdada_de_id`/`herdada_de_nome`; com resposta própria, os dois
vêm nulos. Responder `""` volta a herdar.

Ajustes pós-teste, PR B (REGRAS §2, §3, §6.1.1 e §13.2):

- `t1` volta para a ficha (0026): sai de `restrita` e vem em `GET /api/perguntas` e na ficha
  para todos; na Intermediária da TO é `obrigatoria: true`.
- Automação com `ferramenta_id` herda `s2` e `s4` da plataforma, como dados e low-code: na
  ficha, `herdada_de_id`/`herdada_de_nome` da plataforma e `motivo_da_dispensa` "herda de
  <nome>"; responder nelas é 422. Sem `ferramenta_id`, as duas são perguntadas.
- Dados, low-code e automação **sem** `ferramenta_id` mandam `hospedagens` (onde roda), que
  vale como nos demais; com `ferramenta_id`, `hospedagens` continua 422.
- `respostas_do_registro.fornecedor` vale também na TO (`campo` = `sinais`/`supervisorio`) e
  nos dados (`uso` = `d`), que pulam "quem construiu". A `o4` o reaproveita na dica.

```json
{ "respostas_do_registro": {"campo": "supervisorio", "fornecedor": "Fabricante X"},
  "hospedagens": ["ot"], "ferramenta_id": null }
```

Rodada AL, AL-2 (REGRAS §1.1, §5.1, §5.3 e §12.1): `PATCH /api/ativos/{id}/paisagem` aceita e
a ficha devolve em `paisagem` os dados do modal: `familia`, `natureza_declarada`,
`lider_da_torre_id` (e `lider_da_torre_nome`), `owner_id` (e `owner_nome`; **OWN-1:** só da lista
de Owners e só o superusuário troca, abaixo), `bp_n2_id` (e `bp_nome`), `bp_nao_se_aplica`,
`responsavel_negocio_nao_se_aplica`, `acesso_canal` (`servicenow` ou `outros`; outro valor é
422), `acesso_outro_canal` e `tecnologias_texto`. Mandar a pessoa (ou o BP) limpa a marca "não se
aplica", e mandar a marca limpa a pessoa; as duas no mesmo pedido são 422. Líder de outra torre ou
BP de negócio que não é item da torre dos BPs é 422 (`campo: "bp"`); mudar de torre sem dizer o líder tira o líder da
torre antiga. **Torre dos BPs (CA-356 a CA-358):** o ativo da torre marcada recebe o BP em `n2_id`,
exigido como o N2 (com "Não sei"), e o `campo` da falta e do 422 segue `n2`, com o texto dizendo
"BP". **CA-362 (decisão do dono do produto):** o BP de negócio (`bp_n2_id`) é opcional em toda
torre, a dos BPs inclusive: o registro, `PUT /registro`, a pré-checagem e `PATCH /paisagem` o
aceitam nela, o valor tem de ser item da torre marcada (senão 422 `campo: "bp"`), e a
`camada_1.bp`, a completude e a pendência `bp` valem como nas outras torres (com "Não se aplica" e
"Não sei"). Vazio ou sem resposta (torre que perdeu a marca) é só pendência: nunca barra o registro
nem o `PUT /registro` (sem falta `bp` na pré-checagem). Mudar o ativo para a torre dos BPs mantém o `bp_n2_id` gravado. Em outra torre o N2
segue como antes. Valor gravado de `bp_n2_id` que aponta para torre
que deixou de ser a dos BPs não se apaga: a ficha e as faltas o leem como sem resposta
(`bp_n2_id` e `bp_nome` nulos, pendência `bp`), e volta a valer se a torre for marcada de novo. A `camada_1` ganha `familia`, `fornecedor`, `torre`, `lider_da_torre`, `owner`,
`bp`, `acesso_canal` e `empresa_terceira`, que entram na completude e no bloqueio do selo. As
ligações (`PUT /dependencias`, registro e leitura) ganham `dados`, separado de `observacao`
(até 1000 caracteres). A o2 guarda o complemento (a empresa terceira) em toda resposta que não é
"Equipe interna da Aegea".

Refinamento de campos, PR 7: `GET /api/inicio` devolve `fichas_a_completar[].grupo` ("Torre · N2") no lugar do nome do responsável. `GET /api/inicio/minhas-fichas` → `{fichas: [{id, nome, papel, completude, pendencias}]}`, só as fichas de que a pessoa ligada ao usuário é Owner (`papel` = "Owner", P115), fora do cache das telas.

Refinamento de campos, PR 6 (cartão de leitura): a ficha traz `plataforma` (`{id, nome, natureza}` da plataforma ligada pela ferramenta, ou nulo) e `partes` (módulos, extensões e partes de solução em uso que rodam dentro dele). A opção "Responsabilidade do fornecedor (SaaS)" só vem nas perguntas de quem roda no SaaS; fora dele, responder com ela é 422.

Refinamento de campos, PR 5 (REGRAS §5.1, §5.3 e §12): `PATCH /api/ativos/{id}/paisagem` aceita `acesso_suporte_url` (link http(s) do catálogo de serviços; outro formato é 422), e a ficha devolve `paisagem.acesso_suporte_url`. A situação de um campo da `camada_1` pode ser `opcional`. `PUT /funcoes` e `PUT /hospedagem` confirmam ao salvar (o `*_confirmada` mandado é ignorado). A pendência de pergunta em "Não sei" tem o texto "A confirmar: <pergunta>", e `selo.bloqueio` cita as pendências.

Refinamento de campos, PR 4 (REGRAS §1 e §3), com a Rodada AL (Q1): `situacao` é opcional
(padrão `em-uso`) e aceita `em-uso`, `implementacao`, `substituicao` e `desativado`; outro valor é
422 "Escolha o status entre as opções da lista.". Em `respostas_da_ficha`, a o2 com uma opção do
catálogo que o registro não oferece é 422 "Escolha quem dá suporte entre as opções do registro.";
`meio` e `frequencia` das ligações fora das listas de `GET /api/dicionarios` são 422. `produto` tem uma chave só, `produto`, obrigatória para `desenvolvida`.
Quem usa (áreas) saiu da API: o registro, a conclusão e o pedido de reclassificação ignoram `areas`, e o `PATCH` da paisagem recusa o campo (422 `Campo desconhecido: areas.`). A ficha, a base (`GET /api/ativos`) e a busca não devolvem mais `area`/`areas`. O componente grava gestão `ti` seja qual for a mandada.
`ferramenta_id` (automação, dados e low-code) liga a plataforma ao ativo e traz o onde roda dela;
com ela, `hospedagens` é 422. `sistemas_que_usam` só vale para componente: cada sistema passa a
depender dele. Ativo inexistente ou descontinuado nesses dois campos é 422. No componente,
`modelo_gestao` pode faltar (vale `ti`); nos demais, faltar é 422. Concluir a classificação
(`POST /api/ativos/{id}/classificacao`) também aceita `sistemas_que_usam`; o pedido de
reclassificação, não (422, P36). A prévia aceita `produto` e conta `p1`/`p2` quando é produto
digital; ferramenta descontinuada é ignorada nela.

`torre_id` é opcional, como no protótipo: sem ele, a torre vem depois, por quem edita o
ativo (P14 de `PENDENCIAS.md`). O funil aceita
também `antes` e `ultima`, de onde sai `descartadas_pela_ultima`.

`funcoes`: as funções de negócio, caixas do Mapa de Capabilities (ids de `GET /api/funcoes`). Fora do
componente, ao menos uma é obrigatória: vazia ou ausente é 422 (`Escolha ao menos uma função de negócio
no Mapa de Capabilities.`). Escolhidas no registro, o ativo já nasce no mapa e as funções nascem
confirmadas; id fora do mapa é 422. No componente, podem ir vazias.

`hospedagens` é opcional: onde ele roda (`saas`, `azure`, `onprem`, `ot`; mais de uma vale).
Respondido no registro, nasce confirmado e já entra na matriz "Onde roda". `confirmar` ou código
fora da lista é 422: quem não sabe não manda nada, e fica a proposta do servidor (`saas` para
fornecedor com gestão do fornecedor; senão `confirmar`). Quem roda dentro de outro sistema
(`dentro = sim`) herda dele, seja qual for a natureza, e mandar `hospedagens` nesse caso é 422.

O servidor:

1. recalcula a natureza (**não confia** na que o front calculou);
2. calcula a camada de arquitetura, a profundidade e os derivados;
3. grava o ativo, a triagem (origem `declarada`) e o evento `registrado`;
4. devolve `201` com a ficha (como em `GET /api/ativos/{id}`) e `na_fila: true`
   se a natureza ficou para confirmar.

Recusa com 409 o nome duplicado e com 422 a tecnologia sem `instancia_propria`.

**OWN-1 (13/12/2026, P106):** registra quem tem `registra_ativo` (superusuário e perfil Owner);
o comum recebe 403 "Registra ativo novo quem tem o perfil Owner, ou um superusuário. Peça o
perfil Owner a um superusuário.".

- **Perfil Owner (não superusuário):** registra em nome próprio. `owner_id` pode faltar ou vir
  com a própria pessoa (`pessoa_id` dele na lista de Owners); o Owner gravado é a pessoa da
  conta (a ligada, a do mesmo e-mail ou uma nova). Outro `owner_id`: 422 "Quem tem o perfil
  Owner registra o ativo em seu próprio nome. Para outro Owner, peça a troca a um
  superusuário.". A ficha devolvida traz `permissoes.editar_ficha: true`.
- **Superusuário:** o Owner é obrigatório (sem `owner_id` nem `owner_informado`: 422 "Escolha o
  Owner do ativo."). Como o responsável técnico, vem por `owner_id` (qualquer pessoa
  cadastrada; que não existe: 422 no campo `owner`) **ou** por `owner_informado: {nome,
  email?}` (os dois juntos: 422). A pessoa digitada é achada pelo e-mail (sem caixa) ou, sem
  e-mail, pelo nome sem acento entre as pessoas sem e-mail, ou cadastrada; é a mesma busca do
  técnico (`achar_ou_cadastrar_pessoa.achar`), e a pré-checagem não grava nada.
- O perfil Owner que manda `owner_informado` leva o mesmo 422 do outro `owner_id`.
- `POST /api/registro/faltas` e `POST /api/ativos/{id}/registro/faltas` devolvem também
  `avisos: [{campo, detalhe}]`: com o Owner sem e-mail nem conta ligada (digitado só pelo nome,
  ou escolhido assim), `{campo: "owner", detalhe: "Owner sem e-mail: ninguém além do
  superusuário edita"}`. Aviso não bloqueia o envio nem o salvar (P137). A ficha traz o mesmo
  texto em `pendencias` (`tipo: "aviso"`, `chave: "owner_sem_email"`, `campo: "owner"`), fora
  da contagem do selo. O técnico e o negócio só são gravados se vierem no corpo.

### Escolher o tipo ao gravar (CA-442 a CA-445)

- `POST /api/ativos`, `PUT /api/ativos/{id}/registro` e as duas pré-checagens aceitam
  `natureza_que_vale`: `"respostas"` ou `"informado"` (outro valor: 422 de validação). Sem
  divergência, é ignorado.
- As pré-checagens devolvem `natureza_a_escolher`: `{pelas_respostas: {codigo, rotulo},
  informado: {codigo, rotulo}}` quando o tipo da régua existe e difere do informado (no registro
  novo, `natureza_declarada`; na edição, a `natureza_declarada` enviada quando ela é do dicionário
  e difere da natureza atual, ou a `natureza` da ficha quando o pedido manda a régua,
  `respostas_do_registro`; sem nenhuma das duas, a natureza da ficha fica e não há pergunta);
  `null` sem divergência.
- Na edição, a `natureza_declarada` que difere da natureza atual muda a classificação (REGRAS,
  "A natureza do campo vale na edição"). Sem régua que dê uma natureza (a do pedido ou a gravada),
  ela vale direto; com a régua dando a mesma, vale a régua, sem pergunta. Módulo ou extensão sem
  principal (o `pai` da régua enviada com `dentro = sim`, ou o que o ativo já tem): falta
  `{campo: "respostas_do_registro", detalhe: "Escolha o sistema principal."}`, 422 no envio; a
  pré-checagem a mostra já antes da escolha, junto com `natureza_a_escolher`. A triagem não é
  exigida. A planilha só grava o campo.
- Na edição, cada campo da classificação (régua, gestão, produto, triagem) enviado igual ao
  gravado conta como não enviado: salvar o modal de novo não muda a classificação, e a régua
  devolvida igual não põe a natureza em jogo. A régua compara as respostas dadas; o produto, na
  forma de hoje; a gestão `null` ou `ns` sem gestão gravada é igual; a triagem omitida ou `null`
  sem triagem vigente também. Chave ou valor fora da lista continua 422. A triagem igual à
  vigente não é regravada. As funções são conferidas pela natureza de depois da edição. A escolha vai ao
  histórico a cada envio aceito que responde à pergunta; o reenvio com a versão antiga é 409. Com
  o campo em jogo, `triagem: null` é a vigente.
- Com divergência e sem `natureza_que_vale`, o envio é 422: `{detalhe: "Pelas respostas o tipo é
  X; você deu Y. Qual vale?", campo: "natureza_que_vale", natureza_a_escolher, referencia}`, e nada é
  gravado. As faltas recusam antes, salvo quando a pergunta veio do campo `natureza_declarada`: aí
  ela vem primeiro, porque as faltas dependem da escolha.
- `informado` sem o que o tipo pede (módulo ou extensão sem `dentro = sim` e `pai`; extensão sem
  `quemDentro` `outro` ou `aegea`): 422 no campo `natureza_que_vale`, e falta com o mesmo campo na
  pré-checagem do registro novo.
- `GET /api/ativos/{id}/historico` traz o item `tipo: "natureza_escolhida"`, com os dois tipos e a
  escolha no texto, `por` e `ocorrido_em`. O ativo que segue na fila depois da edição ganha
  `classificacao_atualizada_na_fila`; o que sai dela, `classificacao_concluida`.

## Ativos e ficha

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/ativos?torre=&situacao=&natureza=&camada=&hospedagem=&q=&pagina=` | `le` | lista da base (§13 das regras), com resumo: natureza, gestão, profundidade, completude, selo, pendências, divergências. Também `limite`, para quem só escolhe um ativo. Sem recorte, traz todas as situações. `plataforma=true` (ajustes pós-teste, D6) deixa só quem pode ser plataforma — fora módulo, extensão, dados e quem ainda não tem natureza —, com componentes e produtos de mercado primeiro, antes do `limite` |
| GET | `/api/ativos/{id}` | `le` | a **ficha inteira**: dados da Camada 1 com a situação de cada campo (`ok`/`proposta`/`falta`/`na`, quem responde), classificação, triagem vigente com origens, camadas 2–5 com as perguntas **já resolvidas para este ativo**, respostas e origens, pendências, completude, divergências abertas, selo, tecnologias e situação de suporte, dependências, pedido de reclassificação pendente, o nome dos responsáveis e do sistema principal, e `permissoes: {editar_ficha, definir_responsaveis, ...}`, que valem para quem pediu (todas iguais: superusuário ou o Owner do ativo). **Refinamento de campos (PR 2):** pergunta retirada não vem; restrita só vem para o superusuário (`restrita_a = {superusuario}`, 0039), com `restrita: true`, e nunca é obrigatória. Cada pergunta traz também `complemento`, `rotulo_do_complemento` e `aceita_evidencia`. **PR 3:** pergunta herdada do sistema principal ou da plataforma traz `herdada_de_id` e `herdada_de_nome`, com a resposta do pai (lida na hora) e `motivo_da_dispensa` "herda de <nome>"; `paisagem.criticidade_origem = derivada` é a proposta que sai da triagem. **DOC-1:** a i10 traz `documentacao: {atual, anteriores[]}` (nas outras perguntas, `null`); cada versão é `{numero, tipo: link\|arquivo, url, evidencia_id, nome, enviada_por, enviada_em}`, com `url` só no `link` (sempre sem usuário e senha embutidos, mesmo que o link antigo os tenha), `evidencia_id` e `nome` só no `arquivo` e `enviada_por` com o nome de quem enviou (nulo se não se sabe). `atual` é a de número mais alto (nulo sem versão); `anteriores` vêm da mais nova à mais velha. As versões vêm com qualquer resposta: a tela mostra a atual só com "Sim". A tela usa para esconder o que não pode; a escrita confere de novo |
| PATCH | `/api/ativos/{id}/paisagem` | edição | edita os campos da Camada 1, inclusive responsáveis, torre e N2 (escolhidos entre os já cadastrados; o histórico guarda quem, quando, antes e depois). O responsável vai por id (`responsavel_tecnico_id`) **ou** por nome (`responsavel_tecnico_informado: {nome, email?}`; os dois juntos é 422): com e-mail, usa a pessoa desse e-mail ou a cadastra ligada à conta; sem e-mail, usa a pessoa de mesmo nome (sem acento nem caixa) ou a cadastra só com o nome; dois homônimos é 422 "escolha na lista". A pessoa só é cadastrada depois de conferida a permissão, e só pelo superusuário: o Owner que informa alguém ainda não cadastrado recebe 403 "escolha uma pessoa da lista". **Recusa** `natureza`, `modelo_gestao`, `profundidade`, `camada_arquitetura`, `pai_id` e `triagem` (422 "A classificação muda pela reclassificação."). Valor novo de `descricao` acima de 4000 caracteres ou de `cmdb_codigo` acima de 200 é 422 (P78; o valor já gravado, mandado igual, passa). `acesso_suporte_url` com usuário ou senha embutidos (`https://user:pass@host`) é 422 "O link não pode trazer usuário nem senha…". Grava a quebra do selo se ele estava aprovado e reaplica os derivados |
| PUT | `/api/ativos/{id}/respostas/{pergunta_id}` | edição | **Refinamento de campos (PR 2):** pergunta retirada é 422 ("saiu da ficha"); restrita para quem não é superusuário é 403; `numero` (o5) aceita só inteiro, com ou sem separador de milhar, e grava o número limpo (422 com texto); `sim_nao` aceita só as opções da pergunta; `complemento` só nas que têm `rotulo_do_complemento` (senão 422) e só fica gravado com "Sim". `{valor, nao_sei, versao, complemento?}`, em que `versao` é a da resposta (0 se ainda não existe) e não mexe na do ativo. Valor vazio apaga. Devolve a ficha. Recusa pergunta dispensada (422 com o motivo). `pergunta_id` pode ser `a3`, a ferramenta da automação, que é campo da Camada 1. Torna a origem `declarada`. **Da etapa 5:** recalcula as ligações que nascem da resposta (§7.2). Quebra o selo quando o valor muda |
| PUT | `/api/ativos/{id}/funcoes` | edição | funções de negócio e `funcoes_confirmadas`; fora do componente, lista vazia é 422 |
| PUT | `/api/ativos/{id}/hospedagem` | edição | lista de hospedagens e `hospedagem_confirmada` |
| PUT | `/api/ativos/{id}/registro` | edição | FN-2 (D5): a edição pelo registro numa transação e numa `versao` (a ficha volta com a versão seguinte). Corpo: `versao` e só os campos enviados, os de `PATCH /paisagem` mais `fornecedor` (fecha a P102), `funcoes`, `hospedagens`, `respostas_da_ficha`, `ligacoes`, `sem_dados` e `campos_nao_sei`. Em `ligacoes`, `fluxo`, `meio`, `frequencia` e `mantido_por` omitidos mantêm os da mesma ligação já gravada; `null` explícito esvazia (o `fluxo` volta a `negocio`). O "Não sei" substitui o valor (o antigo fica na trilha) e responder tira a marca; valor e marca juntos é 422 com o `campo`. O nome é 422 ("não muda por aqui"). **CA-442:** `respostas_do_registro` (a régua inteira, sem `fornecedor`, que é 422 no campo `fornecedor`), `modelo_gestao` (`ns` deixa ou põe na fila), `produto` e `triagem` são editáveis e recalculam a classificação (o omitido vem do gravado; sem triagem gravada, 422 no campo `triagem`); a régua incompleta, a gestão ou o produto sem resposta são faltas que a edição cria; com o tipo das respostas diferente do da ficha vale `natureza_que_vale` (acima, CA-443); mudou a classificação, o ativo na fila a conclui (CA-445) e o de fora dela é reclassificado, com o selo quebrado; os derivados `natureza`, `pai_id`, `profundidade` e `camada_arquitetura` são 422 "O tipo, o sistema principal, a profundidade e a camada saem das respostas…"; `situacao = desativado` é 422 (D11). **CA-439:** o que já faltava no registro antes do pedido **não recusa** a edição: grava o que mudou, e o que falta segue como pendência da ficha (a ficha lista pela regra da completude, §5.3, em que descrição e status "a confirmar" são opcionais e o tipo declarado só conta com "Não sei"). Só a falta que a edição **cria** é 422, com o `campo` e, com mais de uma, `faltas: [{campo, detalhe}]`: um obrigatório que estava respondido e o pedido deixa sem resposta (mandar `null`, `hospedagens: []`, `situacao: "confirmar"`), ou um que passa a se aplicar pelo que o pedido muda e veio sem resposta (a empresa terceira quando o suporte passa a ser de terceiro). A conta é por `campo`: o que já estava na lista de faltas antes do pedido não recusa. As outras recusas ficam (permissão, 409, valor fora da lista, descrição curta enviada, marca recusada, campo só leitura). O registro novo (`POST /api/ativos`) segue recusando com todas as faltas (CA-441). 409 com a frase de versão desatualizada; só o superusuário troca o Owner |
| POST | `/api/ativos/{id}/registro/faltas` | edição | a pré-checagem em modo edição: o mesmo corpo do `PUT`, as mesmas faltas, sem gravar. O formato é `{faltas, avisos, natureza_a_escolher}`, com todas as faltas depois da edição; o `PUT` só recusa as que a edição cria (CA-439); `natureza_a_escolher` (CA-443) |
| POST | `/api/ativos/{id}/desativacao` | edição | situação `desativado` (o histórico fica). A ficha passa a trazer `paisagem.descontinuado_em`, lido do evento `desativado` do histórico (README de refinamento de campos, B12). **Descontinuar é definitivo** (P23): `PATCH .../paisagem` com outra situação num ativo descontinuado é 422 |
| GET | `/api/ativos/{id}/historico` | `le` | `ativo_evento` ∪ `ativo_auditoria`, do mais novo para o mais antigo (a reclassificação com justificativa tem `texto` = `<frase> Justificativa: <justificativa>`, REGRAS §10, F60): `[{tipo, texto, campo, valor_anterior, valor_novo, valor_anterior_nome, valor_novo_nome, por, ocorrido_em}]`. As respostas de pergunta restrita só aparecem para os papéis de `restrita_a` (refinamento de campos, PR 2). **CA-288:** nos campos do ativo que guardam id (`torre_id`, `n2_id`, `bp_n2_id`, `lider_da_torre_id`, `owner_id`, `responsavel_tecnico_id`, `responsavel_negocio_id`), `valor_anterior_nome` e `valor_novo_nome` trazem o nome da torre, do N2, do líder ou da pessoa; nulos nos demais campos e quando o id não existe mais |
| POST | `/api/ativos/{id}/evidencias` | edição | upload (`multipart`: `arquivo` e `pergunta_id`) para o Blob. Limites: `BLOB_TAMANHO_MAXIMO` (padrão 500 MB) e, para planilha, `BLOB_TAMANHO_MAXIMO_DA_PLANILHA` (padrão 25 MB). A ficha os informa em `tamanho_maximo_da_evidencia` e `tamanho_maximo_da_planilha`. A ficha lista as evidências em cada pergunta. O limite de 1 MiB das outras rotas não vale aqui. **DOC-1:** `pergunta_id = i10` é 422 'A documentação se envia por "Atualizar documentação", que guarda as versões.' (o arquivo da i10 entra por `POST .../documentacao/arquivo`) |
| GET | `/api/ativos/{id}/evidencias/{eid}` | `le` | download pela API. Evidência de pergunta restrita só para o superusuário (403); o histórico também esconde o evento dela (refinamento de campos, PR 2) |
| POST | `/api/ativos/{id}/documentacao` | edição | **DOC-1 (13/12/2026, P103):** `{url, versao_atual}` cria a versão seguinte da documentação (i10) como `link`. `versao_atual` é o `numero` da versão atual que a tela mostra (0 sem nenhuma); desatualizado, ou outra versão gravada com o mesmo número ao mesmo tempo, é 409 "A documentação mudou enquanto você editava. Recarregue a ficha e tente de novo." Link fora de http(s), acima de 2048 caracteres ou com usuário e senha é 422. Devolve 201 com `{atual, anteriores}` (o mesmo `documentacao` da ficha) e grava o evento `documentacao` no histórico |
| POST | `/api/ativos/{id}/documentacao/arquivo` | edição | **DOC-1:** `multipart` com `arquivo` e `versao_atual`. Guarda o arquivo no Blob como evidência da i10 (tipos, tamanho e conferência dos bytes da evidência: 422; corpo acima do teto do upload: 413) e cria a versão seguinte como `arquivo`. Depois do envio, o ativo é travado e a permissão (403), a i10 e o número (409) são conferidos de novo, antes de gravar a evidência; qualquer recusa depois do envio apaga o arquivo do Blob. Devolve 201 com `{atual, anteriores}`. Grava só o evento `documentacao`, sem o "Evidência anexada". O download é o da evidência |

**edição** é superusuário ou o Owner daquele ativo (`politica.pode_editar_ficha`): a conta
ligada à pessoa de `owner_id` (`pessoa.usuario_id`; ligada, só ela e o e-mail não é consultado) ou, se a pessoa
não tem conta ligada, cujo e-mail de login (a alegação
`preferred_username`, ou `email`, ou `upn` do token, guardada em `usuario.email`) é o e-mail
dessa pessoa (e a ligação é gravada nesse primeiro casamento), sem caixa nem espaço nas pontas, com a conta ativa e o acesso em vigor. O perfil
não conta: a conta Comum que entra depois com o e-mail da pessoa já edita. Pessoa sem e-mail
nem conta não dá permissão a ninguém além do superusuário, os responsáveis técnico e de negócio
não dão edição, e a ligação nunca é pelo nome: um homônimo não é Owner. O e-mail é único no
cadastro de pessoas, então a conta casa com uma pessoa só. A recusa é 403 "Só o Owner deste ativo, ou um
superusuário, altera esta ficha. Peça a um deles.".

**OWN-1 no `PATCH .../paisagem`:** mandar um `owner_id` diferente do gravado exige o
superusuário (outro: 403 "Só um superusuário troca o Owner do ativo. Peça a um
superusuário."); o mesmo `owner_id` reenviado não é troca. O Owner novo é uma pessoa cadastrada
(`owner_id`) ou digitada (`owner_informado: {nome, email?}`, como o técnico, e sempre troca:
só o superusuário). Pessoa que não existe: 422 no campo `owner`; esvaziar o Owner (nulo): 422
"Escolha o Owner do ativo.". Técnico e negócio continuam editáveis por quem edita a ficha.

## Classificação, fila e reclassificação

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/fila-de-classificacao` | `le` | ativos na fila, com o motivo, que lista todas as respostas "Não sei" (`Falta saber: quem construiu, se roda dentro de outro sistema.`). Sem "Não sei", o motivo é `sem natureza` ou `modelo de gestão a definir` (README de refinamento de campos, B4) |
| POST | `/api/ativos/{id}/classificacao` | edição | conclui: `{natureza, principal_id?, modelo_gestao?, sistemas_que_usam?}` (§10.1 das regras; a régua, a triagem e o produto ficam), ou o corpo de antes (o do registro, sem nome e descrição e sem os blocos do registro em fluxo único: paisagem, `respostas_da_ficha`, `ligacoes`, `sem_dados`). As duas formas juntas, ou nenhuma: 422 no campo `natureza`. Só para ativo na fila (409 se não estiver) |
| POST | `/api/ativos/{id}/reclassificacoes` | edição | reclassifica **na hora** (§10 das regras): `{natureza, principal_id?, modelo_gestao?, justificativa?}` (§10.1), ou o corpo de antes (respostas do registro, gestão, produto, triagem e `justificativa` opcional). 201 com a ficha já reclassificada; `reclassificacao_pendente` vem nulo. 409 se o ativo está na fila |
| GET | `/api/reclassificacoes?situacao=…` | `le` | os pedidos gravados antes da reclassificação direta, só para leitura. `situacao`: `pendente`, `aprovado`, `recusado` ou `arquivado`. Sem `decide_reclassificacao`, vêm só os pedidos da própria pessoa |

A rota `POST /api/reclassificacoes/{pid}/decisao` saiu: não há mais aprovação (405).

## Divergências e selo

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/ativos/{id}/divergencias` | `le` | as abertas, com opções de correção. Cada opção tem `tipo` (`triagem`, `gestao`, `campo`, `resposta`) e o `patch` que a aplica. `aguardando_reclassificacao` vem sempre falso |
| POST | `/api/ativos/{id}/divergencias/{did}/resolucao` | edição | `{assinatura, justificativa}` (10+). 409 se a assinatura mudou |
| POST | `/api/ativos/{id}/divergencias/{did}/correcao` | edição | `{opcao}`. Aplica a correção escolhida. Toda opção aplica direto, sem perguntas (§8.5 das regras): `triagem` muda só aquela resposta da triagem; `gestao` muda o modelo de gestão; natureza, principal e régua ficam. Mesmas permissões da edição. As correções `triagem` e `gestao` gravam a divergência como resolvida (`via = correcao`); `campo` e `resposta` a resolvem mudando o dado que a causava |
| GET | `/api/ativos/{id}/selo` | `le` | `estado` (`nunca`, `aprovado`, `verificar`), `motivos`, `vence_em`, `dias_para_vencer`, `aprovado_por`, `aprovado_em`, `aprovador` (nome, papel, `sem_acesso`), `meses_de_validade`, `bloqueio`, `pode_aprovar`. A ficha traz o mesmo em `selo` |
| POST | `/api/ativos/{id}/selo` | o Owner do ativo ou superusuário | aprova. Quem não pode: 403 "Só o Owner deste ativo, ou um superusuário, aprova o selo. Peça a um deles a conferência da ficha."; bloqueado: 409 com a mensagem do bloqueio. O responsável técnico e o de negócio não aprovam. `aprovador` da leitura é o Owner do ativo (`papel: "Owner"`; `sem_acesso` quando a pessoa não tem conta que possa ser Owner: sem conta, sem o perfil, desativada ou com o acesso vencido), e o papel gravado é "Owner", ou "plataforma" quando aprova um superusuário que não é o Owner |

## Dependências e impacto

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/ativos/{id}/dependencias` | `le` | `{recebe, envia, depende_de, derruba, externos, funcoes_afetadas, sem_dados, sem_infra, sem_impacto}`. Cada ligação traz os nomes, quem declarou e `editavel`. A ficha traz o mesmo em `dependencias`. Módulo e extensão em uso vêm como ligação `tipo = dentro` (`fonte = registro:dentro`, `id` = o do filho, `editavel = false`): em `derruba` na ficha do pai e em `depende_de` na do filho (REGRAS §7.3) |
| PUT | `/api/ativos/{id}/dependencias` | edição | `{versao, substituir?, ligacoes, funcoes_afetadas, sem_dados, sem_infra, sem_impacto}`, com a versão do ativo. `substituir` = `tudo` (padrão): substitui as ligações **declaradas neste ativo** (`d1`/`d2`/`d3`/`d4`), as funções afetadas e as três marcas. `substituir` = `dados`: substitui só as ligações `dados` e `sem_dados`; as de infraestrutura e de "para junto", as funções e as marcas `sem_infra` e `sem_impacto` ficam. Com `dados`, ligação `infra` ou `para`, ou os campos `funcoes_afetadas`, `sem_infra` ou `sem_impacto` no corpo, mesmo vazios, dão 422 "Com substituir dados, mande só as ligações de dados e a marca sem_dados; para mudar infraestrutura, o que para junto ou funções, use substituir tudo."; outro valor dá 422. As de `fonte = resposta:*`, as da varredura e as declaradas na outra ponta não são tocadas. Em cada ligação, `grau`, `fluxo`, `meio`, `frequencia` e `mantido_por` omitidos mantêm o valor da mesma ligação já gravada; `null` explícito esvazia (`grau` e `fluxo` voltam ao padrão do tipo). Devolve a ficha (REGRAS §7.1) |
| GET | `/api/dependencias` | `le` | todas as ligações, para a tela de Impacto |
| GET | `/api/dependencias/mais-conectadas` | `le` | a tela inicial das Interdependências (daily de 19/11/2026): `?limite=` (1 a 50, padrão 12), `?torre=` e `?situacao=` como as telas. `[{id, nome, conexoes, a_confirmar, criticidade}]`: os sistemas da base com dependência, por número de conexões (as duas pontas, confirmadas e "a confirmar"), e o nome no empate |
| GET | `/api/dependencias/nao-cadastradas` | `administra_acessos` | a tela "Ligações sem cadastro" (CA-420 a CA-422, REGRAS §7.2): `[{chave, nome, n_ativos, ativos: [{id, nome, torre\|null, sentidos: ("recebe"\|"envia")[]}]}]`, um item por sistema fora do inventário citado nas ligações declaradas (sem a sugestão da varredura), agrupado pelo nome normalizado (`chave`); `nome` é a grafia mais citada; `n_ativos` conta ativos distintos; o nome que bate com um ativo do inventário não entra. Mais citados primeiro, depois o nome; os ativos em ordem de nome. Owner e comum: 403 "Seu perfil não administra acessos." Cada linha traz também `juntados: [{id, chave, nome}]`, os nomes que o superusuário juntou a ela (CA-424), todas as junções vigentes do principal, mesmo a de um nome que nenhuma ligação cita mais (aparece com a chave) |
| POST | `/api/dependencias/nao-cadastradas/juncoes` | `administra_acessos` | junta um nome a um principal (CA-424 a CA-426, REGRAS §7.2): `{nome, principal}` (até 1000 caracteres cada, como aparecem na tela; o servidor normaliza). 201 `{id, nome, principal, decidido_em}`, com os dois normalizados. 422 com nome vazio, igual ao principal, que nenhuma ligação declarada cita ou que já é de um ativo; 409 "Este nome já está num grupo. Separe antes de juntar de novo." quando o nome já é juntado ou principal de um grupo vigente; 409 quando o principal já foi juntado a outro (junte ao principal dele, ou separe essa junção antes de formar outro grupo). Só agrupa na tela: o texto das fichas não muda |
| DELETE | `/api/dependencias/nao-cadastradas/juncoes/{id}` | `administra_acessos` | separa (CA-425): 204, marcando `desfeito_por` e `desfeito_em` sem apagar a decisão. 404 se a junção não existe; 409 "Esta junção já foi desfeita. Recarregue a página." |
| GET | `/api/impacto/{id}` | `le` | a simulação: `{id, nome, criticidade, tolerancia, param: [{id, nome, nivel, criticidade, tolerancia, via}], degradam, possiveis, funcoes: [{id, nome, bloco, estado, por, total, declarada}], cobertura: {fichas, informam_infra, informam_para}, depende_de: [ItemLigacao], externos: [ItemLigacao]}`. **CA-370 a CA-374:** `depende_de` e `externos` são só leitura e espelham o mapa de dependências da ficha (`GET /api/ativos/{id}/dependencias`), com a ligação `ficha:d2`/`ficha:d3` e a "a confirmar"; os números (param, degradam, possiveis, funcoes, cobertura) não mudam. `depende_de` junta "depende de" e "recebe" do mapa (infra, para, dados que entram, o pai de quem roda dentro); `externos` traz as ligações com quem está fora do inventário, nos dois sentidos. `ItemLigacao = {id: uuid\|null (nulo se fora do inventário), nome (do ativo ou o texto digitado), sentido: "entra"\|"sai", tipo ("dados"\|"infra"\|"para"\|"dentro"), grau\|null, dados: bool (tipo = dados), fluxo\|null, descricao_dados\|null, a_confirmar: bool, fora_do_inventario: bool}`. Mesma permissão (`le_inventario`) do mapa da ficha. As frases ficam na tela. Módulo e extensão do ativo param junto, com `via` de `tipo = dentro` e `observacao` "roda dentro de <pai>" |

## Catálogo de tecnologias

| Método | Rota | Quem | O que faz |
|---|---|---|---|
| GET | `/api/tecnologias?tipo=&situacao=&radar=&q=` | `le` | com a situação de suporte calculada, o nº de ativos em uso que usam (`n_ativos`) e `pode_excluir` (nenhuma ligação, nem com ativo descontinuado) |
| GET | `/api/tecnologias/{tid}` | `le` | a tecnologia e os ativos que a usam, com `excecao_ate` |
| POST | `/api/tecnologias/pre-checagem` | `cadastra_tecnologia` | avisos: duplicado, nome de ativo |
| POST | `/api/tecnologias` | `cadastra_tecnologia` | cadastra (§11.1). Devolve a situação calculada e a proposta de radar. Versão com marcador de atualização → 422 |
| DELETE | `/api/tecnologias/{tid}?versao_registro=` | `cadastra_tecnologia` | exclui a tecnologia que nenhum ativo usa: `ativa = false` e evento em `tecnologia_evento`; 204. 409 "Desligue dos ativos antes." com ativo ligado; 409 com `versao_registro` velha |
| PATCH | `/api/tecnologias/{tid}` | `cadastra_tecnologia` | datas e fonte, com `versao_registro`. Radar decidido fica; proposta acompanha as datas. Mudar a data quebra o selo de quem usa a tecnologia; `selos_que_mudam` diz quantos estavam aprovados |
| PUT | `/api/tecnologias/{tid}/radar` | `define_radar` | `{versao_registro, radar, fonte}`. Radar nulo é "a definir": também é decisão, e a proposta não volta |
| PUT | `/api/ativos/{id}/tecnologias` | edição | `{versao, tecnologias: [ids]}`, com a versão do ativo. Liga e desliga. Devolve a ficha. 422 se o ativo é só SaaS ou módulo; 409 se `proibido` em ativo novo sem exceção |
| POST | `/api/ativos/{id}/excecoes` | edição | `{tecnologia_id, valida_ate, justificativa}`. Vale antes da ligação: é ela que libera ligar uma tecnologia proibida. 409 se já há uma válida. Devolve a ficha |
| DELETE | `/api/ativos/{id}/excecoes/{eid}` | edição | revoga (`revogada_em`). Devolve a ficha |

## Identificadores técnicos (varreduras, V1)

Os de um ativo: quem edita o ativo (superusuário ou o Owner do ativo). O mapa de todos: só o superusuário (REGRAS §15.1).

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| GET | `/api/ativos/{id}/identificadores` | edição | `[{id, tipo, rotulo, valor, observacao, criado_em, outros_ativos: [{id, nome}]}]` |
| POST | `/api/ativos/{id}/identificadores` | edição | `{tipo, valor, observacao?}` → 201 com o item e `avisos: [{ativo_id, nome}]`. Formato errado ou tipo desconhecido → 422; repetido no ativo → 409 |
| DELETE | `/api/ativos/{id}/identificadores/{iid}` | edição | 204. Identificador de outro ativo → 404 |
| GET | `/api/identificadores/tipos` | owner | `[{codigo, rotulo, exemplo}]`, na ordem. Fica fora de `/api/dicionarios`, que todos leem |
| GET | `/api/identificadores?tipo=&formato=csv` | `mantem_identificadores` | o mapa: `[{ativo_id, codigo, nome, tipo, valor}]`. Com `formato=csv`, arquivo `;` em UTF-8 com BOM; célula que começa com `=`, `+`, `-` ou `@` sai com apóstrofo, para o Excel não a ler como fórmula |

A ficha (`GET /api/ativos/{id}` e toda resposta que devolve a ficha) traz `identificadores`
só para quem edita o ativo; para os outros a chave não existe, nem como lista vazia. Mexer
nos identificadores não muda a `versao` do ativo nem quebra o selo.

A marca da plataforma da varredura (tipo `plataforma_da_varredura`) é a exceção: pôr ou tirar
pede `mantem_identificadores` (o Owner recebe 403). Pô-la liga os detalhes do Databricks já
gravados à plataforma e sugere as ligações `dados` a confirmar. Cada sugestão criada ou
renovada sobe a `versao` do ativo de origem dela: a plataforma, nas de leitura; o ativo, nas de
escrita. A igual ou descartada não muda nada. Se uma sugestão não pode ser gravada, nada
entra e a resposta é 422 (REGRAS §15.9). `GET /api/eu` traz
`bandeiras.mantem_identificadores` (o mapa, só o superusuário).

## Sugestão da varredura (varreduras, V2)

REGRAS §15.2. "Edição" é a mesma das respostas: quem pode editar a ficha do ativo.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| POST | `/api/ativos/{id}/varredura/confirmacao` | edição | `{versao, itens: [{alvo, ref}]}` ou `{versao, todos: true}`, um dos dois. `alvo` ∈ `resposta`, `hospedagem`, `tecnologia`, `dependencia`, `identificador`; `ref` = `pergunta_id`, `hospedagem`, `tecnologia_id`, o `id` da dependência ou o `id` da sugestão de identificador. `todos: true` não inclui as sugestões de identificador. Confirmar o identificador grava-o no ativo, com o evento sem o valor. Devolve a ficha. Versão antiga → 409; item que não é sugestão → 422 |
| POST | `/api/ativos/{id}/varredura/descarte` | edição | `{versao, itens}`. Devolve a ficha |

Na ficha: cada pergunta traz `origem` e, com `varredura`, `varredura: {fonte, em,
evidencia}`; `paisagem.hospedagem_varredura`, `tecnologias[].varredura` e, nas ligações,
`a_confirmar` e `varredura`; a ligação já confirmada que veio da varredura traz
`veio_da_varredura: {fonte, em, evidencia}` (a fonte, a data da coleta e as contagens da
sugestão confirmada, P185), `null` na digitada, na de resposta e na a confirmar. Bloco novo `a_confirmar: {respostas, hospedagem, tecnologias,
dependencias, total}`. A divergência `varredura-<pergunta>` ou `varredura-hospedagem` corrige
pela opção `varredura` em `/divergencias/{did}/correcao` e se mantém pela `/resolucao`.
`GET /api/ativos?a_confirmar=true` filtra os ativos com sugestão pendente, e cada linha traz
`a_confirmar` (quantas). `GET /api/inicio` traz `numeros.sugestoes_da_varredura` e o sinal `sugestoes_da_varredura` em Pendências, com a lista de ativos.

Sugestão de identificador por nome parecido ou pela ligação entre as fontes (varreduras brutas,
1B e casamento prévio; REGRAS §15.2): a ficha traz `sugestoes_de_identificador: [{id, tipo,
rotulo, valor, nome_na_varredura, fonte, coletado_em, motivo, semelhanca, texto,
dados_guardados}]`, **só para quem edita** (para os outros a chave não existe). `motivo` é
`nome_parecido` ou `ligacao_entre_fontes`; `semelhanca` (0 a 1) só no nome parecido, `null` na
ligação; `texto` é a pergunta pronta (na ligação, o caminho até o identificador já confirmado).
`dados_guardados` (inteiro, aditivo) diz quantos dados da varredura estão guardados à espera da
sugestão (envio único, REGRAS §15.2): confirmada, eles entram no ativo na hora, sem um novo
envio, e o histórico ganha "N dados guardados da varredura entraram com o identificador
confirmado (Databricks: 2 detalhes, 1 ligação)" (o total e as contagens por fonte e grupo das
linhas levadas ao aplicador por essa confirmação, em todos os ativos que receberam, também em
`dados.por_fonte` do evento; mais "; M não entraram (...)" quando algum ficou de fora;
`dados.nao_entraram` no evento); o outro ativo que recebeu dados por essa confirmação (a outra
ponta, o dono do aplicativo) ganha "Dados guardados da varredura levados ao ativo pela
confirmação de um identificador em outro ativo (…)", com `dados.por_fonte`; sem dado guardado,
não há evento; descartada, eles se apagam. `0` quando nada ficou guardado. Ordem: a ligação
primeiro, depois o nome parecido, o mais parecido primeiro. Confirmar e descartar pelas rotas acima, com `alvo: "identificador"` e `ref` = `id`.
Não entram no `a_confirmar` nem nas contagens da base. `ref` que não é sugestão pendente do ativo → 422 "Esta sugestão de identificador mudou ou já foi decidida. Atualize a ficha e escolha uma sugestão pendente deste ativo." (a coleta mais nova troca o `id` da sugestão).

## Uso medido (varreduras, V3)

REGRAS §15.3.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| PUT | `/api/ativos/{id}/uso` | edição | `{pessoas_que_usam?, acessos_30d?, sem_uso_90d, medido_em?, versao}`; `versao` é a do uso, 0 se ainda não há medição. Grava `declarada`, com hoje se `medido_em` não vier. Devolve a ficha. Incoerente ou no futuro → 422; versão antiga → 409. Não muda a `versao` do ativo |

A ficha traz `uso: {pessoas_que_usam, acessos_30d, sem_uso_90d, medido_em, origem, fonte,
antiga, versao}` ou `null`, e, para quem lê, `uso_90d: {situacao, fontes: [{fonte,
com_atividade_90d, acessos, coletado_em, cobre}], fontes_que_cobrem, fontes_sem_coleta}`, com
`situacao` ∈ `sim`, `nao`, `sem_informacao` (usado nos últimos 90 dias, pelas fontes da
varredura; 1B). `GET /api/ativos?sem_uso_90d=true` filtra pela medição mais recente,
e cada linha traz `sem_uso_90d`; `GET /api/inicio` traz o sinal `sem_uso_90d` (P67). A divergência
`uso-situacao` corrige pela opção `substituicao`. As contagens vão até 2.147.483.647.

## Importador da varredura (varreduras, V4)

Não é rota: é o comando `python -m app.comandos.importar_varredura --arquivo <csv> [--aplicar]`
(REGRAS §15.4). Sai com 2 se o arquivo não abre ou o cabeçalho está errado; as linhas
inválidas não param o arquivo, saem `rejeitada` no relatório.

## Detalhes da varredura (D1)

REGRAS §15.5. Só leitura; os dados entram pelo comando `importar_detalhes_da_varredura` ou pela
coleta bruta do Databricks (§15.9). Cada objeto traz `sentido` (`leitura`, `escrita`,
`leitura_e_escrita` ou `null`); `?sentido=` filtra pelo valor exato e pode repetir (outro → 422);
o CSV ganha a coluna `sentido` no fim.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| GET | `/api/ativos/{id}/detalhes-da-varredura?fonte=databricks` | `le_inventario` | `{coletado_em, ligacoes: [{ligacao, outro: {id, nome}, contagens: {catalogo, schema, tabela, view, job, pipeline, conexao, volume}, ultima_atualizacao}]}`; as ligações em que o ativo é qualquer ponta, e `ligacoes: []` sem detalhes |
| GET | `/api/ativos/{id}/detalhes-da-varredura/objetos?fonte=&ligacao=&objeto=&schema=&ambiente=&sentido=&q=&ordem=&pagina=` | `le_inventario` | `{itens, total, pagina}`, 100 por página. `ambiente` e `objeto` podem repetir (o schema aberto pede `objeto=tabela&objeto=view`); `ordem` ∈ `nome`, `acessos`, `atualizado`, `execucoes` (outra → 422); `q` busca no nome sem acento nem caixa. Cada item traz `dado_pessoal` e `storage`, lidos do `detalhe` |
| GET | `/api/ativos/{id}/detalhes-da-varredura/objetos.csv?…` | `le_inventario` | os mesmos filtros, sem página, em CSV `;` UTF-8 com BOM, fórmula como texto |

Com `fonte=azure` (etapa 3): a ligação é o grupo de recursos, `contagens: {web_app, vm, banco, aks, storage, recurso}`, `objeto` ∈ esses, o `detalhe` é "Região X · tipo ARM" e o CSV se chama `detalhes-azure.csv`. Outra fonte, ou objeto de outra fonte, é 422.

A ficha traz `detalhes_da_varredura: {databricks: {coletado_em, ligacoes, objetos} | null, azure: {…} | null}` ou `null`, e, para quem lê, `login: {fonte: "entra", periodo_dias, sucesso, falha, ultimo_login, pessoas_distintas: null, coletado_em}` ou `null` (REGRAS §15.10).

## Importação da varredura pela tela (U1)

REGRAS §15.6. Só `importa_varredura` (Plataforma). Os dois importadores são os mesmos dos comandos;
a tela só decide o tipo pelo cabeçalho e guarda o histórico.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| POST | `/api/importacoes-da-varredura` | `importa_varredura` | multipart `arquivo` (até 10 MB). Lê o cabeçalho: `sugestoes` (V4) ou `detalhes` (D1); outro é 422. **Simula** (nada muda nas fichas), guarda o histórico e devolve 201 com `ImportacaoSaida` |
| POST | `/api/importacoes-da-varredura/{iid}/aplicacao` | `importa_varredura` | multipart `arquivo`: o mesmo da simulação (SHA-256 igual, senão 422), simulado há até 24 horas (senão 422) e ainda não aplicado (senão 409). Aplica e devolve `ImportacaoSaida` com `aplicacao`. Um por vez (trava no banco) |
| GET | `/api/importacoes-da-varredura` | `importa_varredura` | o histórico, do mais novo para o mais antigo, até 50: `[{id, tipo, nome_do_arquivo, tamanho, linhas, situacao, simulada_por, simulada_em, aplicada_por, aplicada_em, por_resultado}]` |
| GET | `/api/importacoes-da-varredura/{iid}` | `importa_varredura` | `ImportacaoSaida`: o resumo acima mais `simulacao`, `aplicacao` (ou `null`) e `aplicar_ate` |
| GET | `/api/importacoes-da-varredura/{iid}/relatorio?de=simulacao\|aplicacao` | `importa_varredura` | o relatório do importador em CSV (`attachment`), o mesmo do comando. Sem aplicação, `de=aplicacao` é 404 |

`simulacao` e `aplicacao` são `{por_resultado, por_alvo (só sugestões), ativos, linhas_rejeitadas,
objetos (só detalhes), itens, total_de_itens}`. `itens` traz até 2.000 linhas do relatório
(`{tipo: linha|ativo, linha, ativo, alvo, valor, fonte, coletado_em, objetos, resultado, motivo}`),
sem a evidência; o CSV traz todas.

### Importação bruta (1A)

REGRAS §15.8. Prefixo `/api/importacoes-da-varredura/brutas`, só `importa_varredura`. O histórico, a
leitura e o relatório de sempre também servem à bruta (`tipo: "bruta"`; o relatório é uma linha por
arquivo, só números). A rota antiga de aplicar (com arquivo) não aplica a bruta (422 ou 404). O histórico e a
consulta fecham antes a bruta parada há 24 horas e apagam o resultado vencido; uma limpeza roda
também a cada 5 minutos dentro do app.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| POST | `/api/importacoes-da-varredura/brutas` | `importa_varredura` | JSON `{arquivos: [{nome, tamanho, cabecalho, sha256, coletado_em?}] (1 a 100), coletado_em?}`. `cabecalho` é a primeira linha (1 a 8 KiB em UTF-8; coluna lida repetida: `recusado`); `sha256` é o SHA-256 dos hashes das partes de 8 MiB, em ordem. Classifica cada arquivo (`aguardando`, `nao_usado`, `repetido`, `recusado` com `motivo`) e devolve 201 `ImportacaoBrutaSaida`. 422: data da coleta faltando ou no futuro (`campo: arquivos.<i>.coletado_em`), nenhum arquivo a enviar (com `arquivos`), fora dos limites (2 GiB por arquivo), arquivos da Azure (ou do Entra ID) com datas de coleta diferentes ("… são da mesma coleta: X tem outra data.") |
| PUT | `/api/importacoes-da-varredura/brutas/{iid}/arquivos/{aid}/partes/{n}` | `importa_varredura`, só quem criou (senão 403) | corpo `application/octet-stream` (outro tipo: 415) de até 8 MiB (413 acima; o middleware recusa acima de 8 MiB + 64 KiB antes de ler), cabeçalho `X-Parte-Sha256`. `n` de 1 em diante, em ordem. 200 `ParteSaida` (o arquivo e `situacao_da_importacao`); a repetida com o mesmo hash é 200 sem efeito; fora de ordem ou com outro conteúdo é 409 com `proxima_parte`; hash do corpo diferente do informado ou tamanho errado é 422. Defeito do conteúdo é 200 com `situacao: "falhou"` e `motivo`. Arquivo que depende de outro da importação ainda não lido inteiro (ligações da Azure antes dos recursos, logins do Entra antes dos aplicativos) é 409 "Envie antes o arquivo X: este depende dele." com `proxima_parte` |
| GET | `/api/importacoes-da-varredura/brutas/{iid}` | `importa_varredura` | `ImportacaoBrutaSaida`: `ImportacaoSaida` mais `arquivos: [{id, nome, tamanho, tipo, fonte, usado, situacao, motivo, repetido_de, aplicado_antes, coletado_em, partes, recebidas, proxima_parte, linhas}]`, para mostrar e retomar o envio |
| POST | `/api/importacoes-da-varredura/brutas/{iid}/aplicacao` | `importa_varredura` | sem corpo: aplica o resultado guardado (um clique). 409 já aplicada, ainda recebendo ou falhou; 422 simulação de mais de 24 horas. Devolve `ImportacaoBrutaSaida` com `aplicacao.por_grupo` |

Na bruta, `simulacao` traz `por_arquivo: [{nome, fonte, tipo, situacao, linhas, casadas,
por_nome_parecido, compartilhadas, sem_correspondencia, rejeitadas, ignoradas,
ignoradas_por_motivo, outras, com_leitor, repetido_de, motivo}]` e `linhas_ignoradas` (a soma das
`ignoradas`; `por_resultado` não as conta). `ignoradas_por_motivo` é `{frase fixa: quantas}` (REGRAS
§15.12); o relatório CSV traz a coluna `ignoradas` logo depois de `rejeitadas`. `itens` vem
vazio (nenhum valor de linha vai para a tela). `situacao` da
importação: `recebendo`, `simulada`, `aplicada` ou `falhou`.

Databricks (etapa 2, REGRAS §15.9): os cinco `dbx_*` usados têm `com_leitor: true`; `outras` conta
`uso_de_pessoa`, `acao_sem_sentido` e `execucao_sem_aplicativo`. `aplicacao.por_grupo` traz
`detalhe_databricks` (`detalhes_gravado`, `detalhes_igual`, `detalhes_ignorado_mais_antigo`,
`objetos`, `ligacoes_sem_o_ativo_databricks`, `ativos_com_erro`, `ativos_que_sumiram` e, com a
plataforma da varredura marcada, as ligações de cada ativo com ela: `ligacoes_<resultado>` e
`ligacoes_com_erro`) e
`ligacao_databricks` (`ligacoes_sugerida`, `ligacoes_igual`, `ligacoes_substituiu_varredura_anterior`,
`ligacoes_ja_descartada`, `ligacoes_coleta_mais_antiga`, `ligacoes_sem_ativo`, `ligacoes_com_erro`).

Illumio (etapa 4, REGRAS §15.11): o TrafficData é o tipo `illumio_trafego`; `outras` do arquivo
traz `ponta_sem_aplicacao`, `mesma_aplicacao` e `data_nao_reconhecida`. Ao aplicar,
`aplicacao.por_grupo` traz `ligacao_illumio` (`ligacoes_<resultado>`, `mesmo_ativo`,
`ativo_ausente`, `ligacoes_com_erro`) e `uso_illumio` (`uso_<resultado>`, `uso_sem_data`,
`ativo_ausente`, `uso_com_erro`), com os resultados de sempre (`sugerida`, `igual`,
`substituiu_varredura_anterior`, `ja_descartada`). Nenhuma rota nova.

Envio único (REGRAS §15.2): quando um achado guardado da importação já casa por um identificador
confirmado entre a simulação e a aplicação, `aplicacao.por_grupo` traz também `dados_guardados`
(`entraram`, `nao_entraram`). Sem esse caso, a chave não aparece. Campo aditivo, sem rota nova.
Cada ativo que recebeu ganha no histórico "Dados guardados da varredura levados ao ativo ao
aplicar a importação (Databricks: 2 detalhes)", com `dados: {importacao_id, por_fonte}`: só a
fonte e as contagens por grupo das linhas levadas ao aplicador (que aplica as regras de sempre),
sem nome de tabela, host ou pessoa.

## Planilha de ativos (.xlsx)

REGRAS §15.7. Baixar é de quem lê o inventário; subir, simular e aplicar são só de `importa_varredura`
(a bandeira da importação da varredura, que só o superusuário tem). As rotas ficam antes de
`/api/ativos/{id}` no app: `planilha` não é um id.

| Método | Rota | Quem | Comportamento |
|---|---|---|---|
| GET | `/api/ativos/planilha` | `le_inventario` | o inventário em .xlsx (`Content-Disposition: attachment; filename="ativos-AAAA-MM-DD.xlsx"`). Abas **Ativos** (uma linha por ativo), **Listas** (valores válidos, ligados como lista suspensa) e **Como preencher**. Colunas da aba Ativos, nesta ordem: `Código (não editar)`, `Versão (não editar)`, `Nome`, `O que faz`, `Situação`, `Criticidade`, `Tempo limite de parada`, `Código na CMDB`, `Acesso ou suporte`, `Torre`, `N2 ou BP`, `Líder da torre`, `BP de negócio`, `Owner`, `Responsável técnico`, `Responsável de negócio`, `Família`, `Fornecedor`, `Outro canal de acesso`, `Link de acesso ou suporte`, `Tecnologias`, `Funções de negócio`, `Onde roda`; depois, uma coluna por pergunta do modal de registro (`PERGUNTAS_DO_REGISTRO`, sem a d1 das Integrações nem a retirada), nesta ordem: o2 (com a coluna da empresa terceira), s4, o3, i8 e i10 (só a resposta; o link da documentação fica fora). A pergunta ativa no catálogo que não é do modal não vira coluna. Cabeçalho `<texto da pergunta> (<id>)`, e a do complemento logo depois (`<rótulo do complemento> (<id>)`). **As colunas das perguntas dependem do papel de quem baixa:** a restrita só vem para os papéis de `restrita_a`, a regra da ficha. Funções e onde roda: várias escolhas numa célula, separadas por `;` |
| POST | `/api/ativos/planilha/simulacao` | `importa_varredura` | multipart `arquivo` (.xlsx, até 10 MB e 2000 linhas de dados). **Simula** (nada muda nas fichas), guarda o histórico e devolve 201 `{id, linhas, resumo: {atualiza, cria, sem_mudanca, recusada}, itens: [{linha, codigo\|null, nome, acao, campos: [cabeçalhos], motivo\|null, aviso\|null}], situacao, aplicar_ate}`. `acao` é `atualiza`, `cria`, `sem_mudanca` ou `recusada`. 422: não é .xlsx, sem a aba Ativos, cabeçalho de coluna fixa mudado ou faltando (diz qual coluna), mais de 2000 linhas, vazio ou acima de 10 MB. A coluna de pergunta que falta não muda nada; a de pergunta restrita a outro papel, preenchida, recusa a linha com frase genérica (sem o texto nem o id da pergunta). `campos` traz os cabeçalhos, inclusive os das perguntas. `aviso`: o que a linha trouxe e não gravou sem ser recusada (na linha nova, as perguntas que valem só para um tipo, ignoradas porque o tipo ainda não está classificado; em qualquer linha não recusada, as colunas que não são da planilha atual que ela preencheu, ignoradas e nunca gravadas: só a coluna fixa que saiu, `Camada (não editar)`, tem o nome citado; qualquer outra (pergunta fora do modal, restrita ou não, pergunta com texto mudado, coluna desconhecida) dá a frase genérica "Colunas que não fazem parte da planilha foram ignoradas. …", sem nome nem id. Só a coluna de pergunta do modal restrita ao papel recusa a linha). Só a o2 tem coluna de complemento. A linha nova exige só `Nome` e `O que faz` |
| POST | `/api/ativos/planilha/{iid}/aplicacao` | `importa_varredura` | multipart `arquivo`: o mesmo da simulação (SHA-256 igual, senão 422), simulado há até 24 horas (senão 422) e ainda não aplicado (senão 409). Aplica pelos casos de uso da ficha só a mudança que a simulação resolveu: a linha que se resolve diferente (listas, perguntas ou pessoas mudaram) é recusada, "Simule de novo". Devolve a mesma forma, com o resultado da aplicação e `situacao: "aplicada"`. Uma importação por vez (trava no banco) |
| GET | `/api/ativos/planilha/importacoes` | `importa_varredura` | o histórico das planilhas, da mais nova à mais velha, até 50: `[{id, nome_do_arquivo, tamanho, linhas, situacao, simulada_por, simulada_em, aplicada_por, aplicada_em, resumo}]` |
| GET | `/api/ativos/planilha/{iid}/relatorio?de=simulacao\|aplicacao` | `importa_varredura` | o relatório em CSV (`attachment`): `linha;codigo;nome;acao;campos;motivo;aviso`. Sem aplicação, `de=aplicacao` é 404 |

O histórico é o da importação da varredura (a mesma tabela, tipo `planilha`); `GET
/api/importacoes-da-varredura` não lista a planilha.
## Leituras

Todas recebem o mesmo recorte (`torre`, `situacao`) pela dependência
`obter_recorte`. A busca aceita o mesmo recorte, mas sem ele procura em todas as
situações. As telas podem atrasar poucos segundos em relação a uma escrita
(`PENDENCIAS.md`, T14).
**CA-407:** em todas estas telas e em `GET /api/ativos` (`torre_id`, `torre_nome`), a torre
do ativo é a do N2 dele hoje (sem N2, a gravada no ativo), e a torre desativada sai, a dos BPs
inclusive (CA-415): o ativo
dela vem com torre nula, como "Sem torre", e o recorte `?torre=` por ela volta vazio. A ficha
(`GET /api/ativos/{id}`) continua com a torre gravada, e a planilha de ativos também: ela é
ferramenta de edição e espelha a ficha. A edição da estrutura (torre, N2, líder e o nome da
pessoa que lidera) não espera o piso do cache nem o TTL da outra réplica: a fotografia das
telas leva a estrutura lida no mesmo instante dos ativos, cada pedido lê a estrutura de agora
(uma consulta), e a estrutura diferente força outra fotografia. A árvore e o agrupado tiram
torre, N2 e líder só da fotografia: no pior caso a tela sai alguns segundos atrasada, sem
perder ativo. `?agrupar=torre` vem na ordem da Administração, com "sem torre" por último.
`GET /api/inicio` devolve também `fichas_a_completar[].torre_id` e `.n2_id`, que distinguem dois
grupos de mesmo nome. `torre_id` é nulo em "Sem torre". `n2_id` é nulo só no ativo sem N2: no N2
de torre desativada, `torre_id` vem nulo e `n2_id` vem preenchido.

| Método | Rota | O que devolve |
|---|---|---|
| GET | `/api/inicio` | os números de §13.1 das regras, cada um com a lista de ids por trás (para o clique), mais indicadores, sinais e fichas a completar. **P115 (14/12/2026):** o painel de pendências é do superusuário (a base inteira, com o cache das telas) e do perfil Owner (tudo contado só sobre os ativos de que ele é Owner, sem os sinais da base inteira `funcoes_sem_sistema` e `fila_classificacao`, fora do cache); o comum leva 403 "As pendências são do Owner e do superusuário. Peça o perfil Owner a um superusuário.". `/api/inicio/minhas-fichas` segue a mesma regra de acesso |
| GET | `/api/capabilities` | blocos → funções, com `ativos[]` e a contagem; `?impacto=<id>` acrescenta `estado` |
| GET | `/api/tech-for-business?agrupar=org\|resp\|natureza\|gestao\|status\|torre` | `arvore` (torre → N2 → owner → ativos) quando `org`; senão, `agrupado`. **CA-407:** a torre desativada não aparece, nem com ativos nem no recorte `?torre=<id>`, e os ativos dela vão para "Sem torre" (`id` nulo); o ativo com N2 fica na torre em que o N2 está hoje. **CA-415:** a torre dos BPs desativada também não aparece; ativa e sem nenhum BP nem ativo, ela não aparece na `arvore`. **CA-416:** na `arvore`, a torre dos BPs vem com `bp = true` e `titulo` vazio, como as outras: a tela mostra o nome cadastrado (`torre`) |
| GET | `/api/tech-for-tech/onde-roda` | por hospedagem, confirmado × proposto |
| GET | `/api/tech-for-tech/risco` | tecnologia × situação × radar, com os ativos e as exceções |
| GET | `/api/tech-for-tech/plataformas` | por plataforma-pai: módulos, extensões de terceiro, customizações, partes e automações, cada um com os riscos |
| GET | `/api/tech-for-tech/padroes` | o radar da Arquitetura e o uso de cada posição |
| GET | `/api/avaliacao` | os grupos e linhas de §13.5, com `base`, `ok` e `falta[]` |
| GET | `/api/busca?q=&limite=8` | sugestões; sem `limite`, a lista completa |

Todas são `le`.

## Exportação

Fora de escopo agora: o front não tem o botão (T3).

## O que mudou para o comum (perfis, 0039, 0047)

O comum (todo papel antigo vira Comum na 0039) passa a levar **403** onde antes o papel
antigo deixava. Ser responsável técnico ou de negócio, ou estar no campo Owner sem o perfil
Owner, não dá nenhuma destas rotas (P106).

| Rota | Antes | Agora, para o comum |
|---|---|---|
| `POST /api/registro/identificacao`, `/funil`, `/profundidade`, `/divergencias`, `POST /api/ativos` | `registra_ativo` (responsável, gestor, levantamento) | 403 "Registra ativo novo quem tem o perfil Owner, ou um superusuário. Peça o perfil Owner a um superusuário." |
| `GET /api/organizacao/sugestoes-de-pessoa`, `GET /api/pessoas/owners`, `GET /api/identificadores/tipos` | quem preenchia pessoa; `mantem_identificadores` (arquitetura) | 403 (superusuário e perfil Owner) |
| `PATCH .../paisagem`, `PUT .../respostas/*`, `/funcoes`, `/hospedagem`, `/dependencias`, `/tecnologias`, `/uso`, `POST .../evidencias`, `POST .../documentacao` e `.../documentacao/arquivo`, varredura (confirmação, descarte), correção de divergência | edição por torre ou `edita_qualquer_ficha` | 403 "Só o Owner deste ativo, ou um superusuário, altera esta ficha. Peça a um deles." |
| `POST .../classificacao` | `classifica_fila` (arquitetura, levantamento) | 403 |
| `POST .../reclassificacoes`, `POST .../divergencias/*/resolucao` | `registra_ativo`/`resolve_divergencia` + edição | 403 |
| `POST .../desativacao` | `define_responsaveis` + escopo | 403 |
| `POST`/`DELETE .../excecoes` | `aceita_excecao` (arquitetura) | 403 |
| `GET`/`POST`/`DELETE .../identificadores` | `mantem_identificadores` (arquitetura) | 403 |
| `POST /api/ativos/{id}/selo` | aprovador com `certifica_ficha` | 403 "Só o Owner deste ativo, ou um superusuário, aprova o selo. Peça a um deles a conferência da ficha." |
| `PUT /api/tecnologias/{tid}/radar` | `define_radar` (arquitetura) | 403 (só superusuário) |
| `POST`/`PATCH`/`DELETE /api/tecnologias`, pré-checagem | `cadastra_tecnologia` (catálogo) | 403 (só superusuário) |
| `GET /api/identificadores` (mapa) | `mantem_identificadores` (arquitetura) | 403 (só superusuário) |
| organização, acessos, importação da varredura | já eram só da Plataforma | 403 (só superusuário) |
| perguntas restritas (ficha, `PUT .../respostas`, evidência) | Arquitetura e Plataforma | não aparecem; gravar é 403 |

As rotas de um ativo valem também para quem tem o perfil Owner e é o Owner daquele ativo;
as do registro, as sugestões de pessoa, a lista de Owners e os tipos de identificador, para
todo perfil Owner. `bandeiras.registra_ativo` do `/api/eu` é a bandeira do perfil (Owner e
Superusuário), sem olhar ativos. Na ficha, `permissoes.*` vem todo `false` para quem não edita.
## Inventário de Agentes de IA

O contrato do pacote está em `inventario-ia/contrato/openapi.yaml` e o resumo em
`inventario-ia/07-api.md`. No portal, as rotas ficam sob `/api/inventario-ia`, com o formato de
erro desta página e a coluna "Quem" de `PERFIS-E-PERMISSOES.md` §7; as diferenças estão em
`PENDENCIAS.md` (IA-V2 a IA-V7). Cada etapa (IA-3 a IA-6) acrescenta aqui a tabela das rotas que
entrega, no mesmo PR.

| Grupo | Rotas | Quem | Etapa |
|---|---|---|---|
| Importações | `GET /importacoes/tipos`, `POST /importacoes`, `GET /importacoes`, `GET /importacoes/{id}`, `POST .../confirmacao`, `POST .../cancelamento`, `POST .../ativacao` | `importa_agentes_ia` | IA-3 |
| Painel | `GET /painel`, `GET /painel/temas/{tema}`, `GET /consumo/detalhe` | `le_inventario` | IA-4 |
| Itens e alertas | `GET /itens`, `GET /itens/filtros`, `GET /itens/exportacao`, `GET /itens/{chave}`, `GET /alertas` | `le_inventario` | IA-5 |
| Governança | `PUT /itens/{chave}/responsavel`, `POST /itens/{chave}/revisoes`, `PUT /itens/{chave}/desativacao` | `governa_agentes_ia` | IA-6 |

As instruções dos agentes não saem em resposta nenhuma (IA-D3, CA-19); por isso não há rota que baixe
o original de uma importação (IA-D15). `GET /importacoes/{id}` traz, além do estado, das contagens,
dos avisos e dos erros, o SHA-256 e os metadados do original (CA-05).

### Importações (IA-3)

Todas sob `/api/inventario-ia`, só para quem tem `importa_agentes_ia`. A importação roda na
própria requisição (IA-D1): o envio responde 201 com a importação no estado em que parou.

| Método | Caminho | Corpo ou parâmetros | Resposta |
|---|---|---|---|
| GET | `/importacoes/tipos` | — | os nove tipos, na ordem da detecção: `tipo_arquivo`, `nome`, `descricao`, `extensoes`, `assinatura` (vazia no HTML), `situacao` (`carregado`, `carregado_com_aviso`, `nao_enviado`, `desatualizado`) e `importacao_ativa` |
| POST | `/importacoes` | `multipart/form-data`: `arquivo`, `data_referencia` (opcional; sem ela, a data `AAAA-MM-DD` do nome ou a do envio) e `tipo_arquivo` (opcional; diferente do detectado rejeita) | 201 com a importação: `concluido`, `aguardando_confirmacao`, `rejeitado` (com `motivo_rejeicao` e `mensagem`) ou `falhou`. 409 com outra do mesmo tipo em andamento; 422 vazio, acima de 50 MB (IA-V17) ou com extensão que não é `.csv`, `.html` ou `.htm`; 503 sem armazenamento |
| GET | `/importacoes` | `tipo_arquivo`, `status`, `pagina`, `tamanho` (1 a 100, padrão 10) | `{itens, total, pagina, tamanho}`, da mais recente para a mais antiga |
| GET | `/importacoes/{id}` | — | a importação: estado, contagens, `avisos` (`codigo`, `mensagem`, `linhas`, `exige_confirmacao`), até 100 `erros` (`linha`, `motivo`, nunca o conteúdo), `sha256`, `nome_arquivo`, `tamanho_bytes`, `data_referencia`, `enviado_por` (nome da conta), `enviado_em` |
| POST | `/importacoes/{id}/confirmacao` | — | relê o original do Blob e importa; volta a `aguardando_confirmacao` se surgiu aviso que a pessoa não viu; 409 fora de `aguardando_confirmacao` |
| POST | `/importacoes/{id}/cancelamento` | — | `cancelado`; 409 fora de `aguardando_confirmacao` |
| POST | `/importacoes/{id}/ativacao` | — | a importação concluída volta a ser a ativa do tipo; 409 se já for a ativa, se não estiver concluída ou se a retenção apagou as linhas (IA-P20) |

Motivos de rejeição: `tipo_nao_reconhecido`, `tipo_divergente`, `arquivo_vazio`,
`muitas_linhas_rejeitadas`, `bloco_json_ausente` e `arquivo_ilegivel` (aspas sem fechar, com a
linha e a coluna na mensagem, IA-D18).

### Painel (IA-4)

Sob `/api/inventario-ia`, para quem tem `le_inventario`. Os números saem das importações ativas,
pelas consultas de `app/banco/consultas_do_inventario_ia.sql`, com os limites da configuração
(`inventario_ia_consumo_alto`, `inventario_ia_dias_parado`) passados à visão `ia_item` na
transação. Sem o inventário ativo, os indicadores vêm nulos e as listas vazias (IA-P28); `fontes`
diz a situação de cada tipo.

| Método | Caminho | Parâmetros | Resposta |
|---|---|---|---|
| GET | `/painel` | — | `{data_referencia, indicadores, graficos, fontes}`: os onze gráficos do contrato; as linhas clicáveis (plataformas, funil, categorias, lacunas, capacidades, empresas) trazem `filtro`, os parâmetros de `GET /itens` que contam a mesma barra. Indicador de um arquivo sem importação ativa vem nulo |
| GET | `/painel/temas/{tema}` | `origem`, `classificacao`, `adocao` ou `consumo` | o tema, com o discriminador `tema`; `recentes` e `mais_sessoes` são os oito itens mais recentes ou com mais sessões. Outro valor: 422 (IA-V3) |
| GET | `/consumo/detalhe` | `tipo` (`dia`, `modelo`, `recurso`) e `valor` | `ambientes` do dia, ou os dez `agentes` do modelo ou recurso, com `chave_item` para abrir a ficha. Dia fora de `AAAA-MM-DD`: 422 |

### Itens e alertas (IA-5)

Sob `/api/inventario-ia`, para quem tem `le_inventario`. Sem o inventário ativo, a lista, as opções
e a exportação vêm vazias, os alertas com total 0 e a ficha é 404 (IA-P30).

| Método | Caminho | Parâmetros | Resposta |
|---|---|---|---|
| GET | `/itens` | os filtros do contrato (`q`, `tipo`, `origem` com vírgula, `plataforma`, `status`, `empresa`, `uso`, `consumo`, `alerta`, `lacuna`, `capacidade`, `categoria`, `recorte`, `mes`), `ordenar` (padrão `total_sessoes`), `direcao` (padrão `desc`, `asc` para `nome`), `pagina` (1 a 100.000), `tamanho` (1 a 100) | `{itens, total, pagina, tamanho}`; nulos no fim nas duas direções, nome e chave desempatam; página além da última vem vazia com o total do filtro. `q` acha o trecho como texto (`%` e `_` não são curinga); `mes` é `AAAA-MM` com mês de 01 a 12. Sem e-mail: a lista mostra a empresa (IA-D9). Valor fora do contrato: 422 |
| GET | `/itens/filtros` | — | opções com total: `tipos`, `plataformas`, `status`, `empresas`, `categorias` e `alertas` (com `rotulo`) |
| GET | `/itens/exportacao` | os mesmos filtros e ordem, sem página | CSV com `;`, UTF-8 com BOM, `attachment` com a data de Brasília no nome; colunas chave, tipo, nome, plataforma, status, empresa, último uso, usuários ativos, créditos faturados e alertas, sem o e-mail (IA-V7). Texto que, sem os espaços do começo, começa com `=`, `+`, `-`, `@` ou `|` sai com apóstrofo |
| GET | `/itens/{chave}` | — | a ficha: dados do item, `responsavel_email` e `responsavel_origem`, `capacidades` (com `tem_instrucoes`, nunca o texto), `classificacao`, `alertas` e `historico` (do mais recente); 404 sem o item |
| GET | `/alertas` | — | as oito regras na ordem de severidade, com `nome`, `severidade`, `regra` (limites da configuração no texto) e `total` |

### Governança (IA-6)

Sob `/api/inventario-ia`, para quem tem `governa_agentes_ia`. Cada ação devolve a ficha atualizada,
com `versao` (a da governança do item; 0 sem registro). O item tem de abrir na ficha: sem ele, ou
sem inventário ativo, 404.

| Método | Caminho | Corpo | Resposta |
|---|---|---|---|
| PUT | `/itens/{chave}/responsavel` | `{email, observacao?, versao}`; observação até 500 caracteres | 200 com a ficha; grava a governança e o evento `responsavel_definido`, mesmo que o e-mail seja o mesmo. Versão desatualizada: 409. E-mail inválido: 422 |
| POST | `/itens/{chave}/revisoes` | `{observacao?}`, opcional; sem versão (IA-V6) | 201 com a ficha e o evento `revisao_solicitada`; só registra (IA-D10). Item sem responsável: 409 que orienta a atribuir um (CA-21) |
| PUT | `/itens/{chave}/desativacao` | `{marcado, observacao?, versao}` | 200 com a ficha; `desativacao_marcada` ou `desativacao_desfeita`. Repetir o valor gravado não grava nem cria evento. Versão desatualizada: 409 |

## FN-2: rotas sem uso no front

Depois da FN-2F, a ficha edita pelo `PUT /api/ativos/{id}/registro`. Estas rotas ficam, sem uso no front, por uma versão (D13, P123): `PATCH /paisagem`, `PUT /funcoes`, `PUT /hospedagem`, `PUT /respostas/{pergunta_id}`, `PUT /tecnologias`, `PUT /dependencias` e `POST /evidencias`. `PUT /uso` continua em uso (D10). Elas saem numa etapa própria, depois do e2e.

A ficha (`GET /api/ativos/{id}`) devolve `campos_nao_sei` e, em cada pendência, o `campo` da API que a tela abre (`descricao`, `cmdb_codigo`, `acesso_suporte_url` e `tecnologias_texto` para as chaves `o_que_faz`, `cmdb`, `acesso_suporte` e `tecnologias`; nas perguntas, o id dela). O passo do modal é da tela, como em `POST /api/registro/faltas`.
