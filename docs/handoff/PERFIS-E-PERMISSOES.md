# Perfis e permissões

O QA do protótipo terminou com **uma** falha, e ela era esperada (cenário I8):
"não há login nem perfis: qualquer pessoa aprova selo, reclassificação e muda
datas". Fechar essa falha é o principal ganho do back.

## 1. Como funciona (mecanismo herdado do back-reputacional)

- **Autenticação:** SSO do Entra ID (OIDC). Não há senha local. O usuário é
  provisionado no primeiro login (`provisionar_usuario`), **sem papel**.
- **Autorização:** papel e escopo vêm do **banco**, nunca do cookie nem de claim
  de grupo. Usuário sem papel não entra (`acesso_log.resultado =
  'negado_sem_papel'`). Convidado externo tem prazo obrigatório.
- **Bandeiras, não nomes:** `dominio/politica.py` lê as bandeiras do perfil e, para
  o ativo, se a pessoa é o Owner dele.
- **Cache de 5 minutos** da autorização, com as duas exceções de lá: prazo vale
  na hora, e revogação pela tela vale no ato.
- **CSRF** por dupla submissão (`X-CSRF-Token`, obtido em `/api/eu`).
- **Escopo de torre** (`usuario_escopo`) não vale mais: a tabela fica, sem uso. A
  **leitura** do inventário é aberta a todo perfil, porque o Impacto e o Mapa precisam
  do grafo inteiro.

## 2. Perfis: superusuário, Owner e comum (0039, 0047)

| Quem | Como se chega | O que faz |
|---|---|---|
| **Superusuário** | concedido por outro superusuário; o primeiro vem de `SUPERUSUARIO_INICIAL_EMAIL` | vê e edita tudo: qualquer ativo, perguntas restritas, vocabulários, catálogo, radar, organização, acessos e perfis, importação da varredura; troca o Owner de qualquer ativo |
| **Owner** (0047) | concedido pelo superusuário em Administração | registra ativos novos, como Owner deles, e edita e aprova o selo dos ativos de que é o Owner |
| **Comum** | concedido; quem é do grupo do Entra (e não é externo) entra como Comum | só lê |

- **Owner do ativo (P106, e a regra do técnico).** É a pessoa do campo Owner do ativo
  (`ativo.owner_id`), escolhida entre as pessoas cadastradas ou digitada (nome, e-mail
  opcional), como o responsável técnico. Uma fonte só por pessoa: ligada a uma conta
  (`pessoa.usuario_id`), só essa conta edita o ativo e o e-mail não é consultado; sem conta ligada,
  edita a conta cujo e-mail de login (`preferred_username`, ou `email`, ou `upn`
  do token, guardado em `usuario.email`) é o e-mail dela, sem caixa nem espaço nas pontas, e nesse
  primeiro casamento a ligação é gravada em `pessoa.usuario_id` (risco residual: P139). O
  perfil da conta não conta: a conta Comum que entra depois com esse e-mail edita os ativos
  dela, sem o superusuário conceder o perfil. A conta precisa estar ativa, com papel e acesso
  não vencido. Um Owner por ativo. Nunca pelo nome: um homônimo não é Owner. Pessoa sem
  e-mail nem conta não dá permissão a ninguém além do superusuário, e a ficha avisa (P137). O
  e-mail é único em `pessoa`, então a conta casa com uma pessoa só. Não há tabela de owners.
- **Vale na hora (13/12/2026).** A conta que recebe o perfil, ou que entra e é ligada à
  pessoa do mesmo e-mail, edita na hora os ativos em que essa pessoa já está em `owner_id`,
  sem "Tornar Owner destes ativos". Ao receber o perfil e ao entrar, a conta que pode ser
  Owner ganha uma pessoa (a do mesmo e-mail, sem diferença de caixa, ou uma nova), para
  entrar na lista de Owners; dar o perfil com o e-mail numa pessoa de outra conta é 409, e o
  login segue sem pessoa.
- **Responsáveis técnico e de negócio** são informação: não dão edição nem aprovam o selo.
  Trocá-los fica no histórico do ativo (quem, quando, antes e depois), pela trilha da 0011.
- **Quem registra** (bandeira `registra_ativo`). Quem tem o perfil Owner registra em nome
  próprio (13/12/2026): vira o Owner do ativo novo, e mandar outro `owner_id` é 422. O
  superusuário escolhe o Owner entre as pessoas cadastradas ou o digita (nome, e-mail
  opcional), e pode escolher a si. O técnico e o negócio não se preenchem sozinhos. Depois do registro, só o
  superusuário troca o Owner.
- **Transição.** Nada muda sozinho nos ativos que já existem. Em Administração, a lista
  "Quem pode virar Owner" (`GET /api/acessos/sugestoes-de-owner`) mostra quem tem conta em
  vigor, é técnico, negócio ou já está no campo Owner de algum ativo e ainda não tem o
  perfil. O superusuário dá o perfil (`PUT /api/acessos/{id}`), e os ativos em que a pessoa
  já está no campo Owner passam a ser dela na hora; para os ativos em que ela é técnico ou
  negócio, ele a torna Owner dos que marcar (`PUT /api/acessos/{id}/ativos-do-owner`).
- **Perguntas restritas:** só o superusuário (as 9 de `destino = 'restrita'`).
- **Selo:** aprova o Owner do ativo (pela conta ou pelo e-mail de login), dentro ou fora da TI, ou o superusuário,
  como contingência (P106, P107).
- **Na dúvida, nega:** toda rota de escrita confere no servidor; conta
  desativada, acesso vencido ou ativo cujo Owner não tem e-mail nem conta, só o superusuário
  altera.

### 2.1 Escolher para o ativo × criar ou editar o que é global

O Owner **escolhe**, para o próprio ativo, entradas que já existem (funções de negócio do
catálogo, tecnologias, torre, N2, pessoas). **Criar ou editar** a entrada global é só do
superusuário. O comum só lê.

| Escolher para o ativo (superusuário ou o Owner daquele ativo) | Criar ou editar global (só superusuário) |
|---|---|
| `PATCH /ativos/{id}/paisagem`: campos, responsáveis, torre e N2 já cadastrados (o Owner, só o superusuário troca) | `/organizacao/*`: torres, N2, mover, remover, líder, business partners, marcar a torre dos BPs e a prévia da troca, pessoas, pessoas do diretório |
| `PUT /ativos/{id}/funcoes`, `/hospedagem`, `/tecnologias` (ligar), `/dependencias`, `/uso` | `POST`/`PATCH`/`DELETE /tecnologias`, pré-checagem; `PUT /tecnologias/{tid}/radar` |
| `PUT /ativos/{id}/respostas/{q}` (restrita: só superusuário), `POST .../evidencias` | `/acessos*`, `/acessos/papeis`, `/acessos/do-diretorio` |
| `POST .../classificacao`, `POST .../reclassificacoes`, `POST .../desativacao` | `/importacoes-da-varredura*` e a planilha de ativos: subir, simular, aplicar, histórico e relatório (`/ativos/planilha*`, `importa_varredura`); baixar o .xlsx é de quem lê o inventário |
| divergência: resolução e correção; varredura: confirmação e descarte | `GET /identificadores` (o mapa de todos os ativos) |
| `POST`/`DELETE .../excecoes` (a exceção é registro do ativo) | |
| `GET`/`POST`/`DELETE .../identificadores` | |
| `POST .../selo`: o Owner do ativo ou superusuário | |

O **registro** (`POST /ativos` e as pré-checagens `/registro/*`), as sugestões de pessoa, a
lista de Owners e os tipos de identificador ficam com o superusuário e o perfil Owner
(bandeira `registra_ativo`). As leituras, com todos, menos a tela "Ligações sem cadastro"
(`GET /dependencias/nao-cadastradas`), só do superusuário (`administra_acessos`, CA-422), que
também junta e separa os nomes dela (`POST`/`DELETE /dependencias/nao-cadastradas/juncoes*`).

## 3. As bandeiras de `papel`

O superusuário tem todas; o Owner, `le_inventario`, `registra_ativo` e
`edita_ficha_propria`; o comum, só `le_inventario`. O código lê as bandeiras (a
`administra_acessos` é a que diz "superusuário"; a `edita_ficha_propria` é a que deixa o
Owner do ativo editá-lo); as de edição por torre e de qualquer ficha ficam na tabela sem uso.

## 4. Papéis antigos (0005 a 0036)

`leitura`, `responsavel`, `gestor_torre`, `levantamento`, `arquitetura`, `catalogo` e
`plataforma` ficam **inativos** (nenhuma linha se apaga). Na 0039, cada atribuição antiga
foi copiada para `papel_atribuicao_anterior` (papel, escopo de torres, quem e quando
concedeu) e a pessoa passou a Comum: **ninguém vira superusuário sozinho**, nem quem era
Plataforma. A restrição antiga das perguntas fica em `pergunta_restricao_anterior`.
`python -m app.comandos.relatorio_de_perfis` lista, só lendo o banco, cada pessoa com o
papel antigo, o perfil novo e de quantos ativos a pessoa da conta está no campo Owner, e
conta os ativos em uso sem Owner que os edite (ninguém no campo, ou uma pessoa sem conta
que possa ser Owner). Para voltar atrás: `scripts/reverter_0039.sql` (`docs/DEPLOY.md`).

## 5. Matriz de rotas

Rota por rota, a permissão está na coluna "Quem" de `API.md`, conferida por
`tests/test_permissoes_por_rota.py`: cada perfil chama todas as rotas, e cada rota de
um ativo é chamada pelo superusuário, pelo Owner do ativo, pelo Owner de outro ativo,
pelos responsáveis técnico e de negócio com conta, pela pessoa no campo Owner sem o
perfil, pelo comum, pelo Owner sem conta e pelo homônimo. Quem pode recebe o status que o
caso de uso dá ao corpo do teste; os outros, 403.

## 6. O primeiro superusuário e a recuperação

- `SUPERUSUARIO_INICIAL_EMAIL` (configuração do servidor, nunca no código) e o mesmo e-mail
  na tabela `superusuario_inicial` (gravada só pelo administrador do banco) promovem a
  conta desse e-mail (sem diferença de maiúsculas) no login, **só enquanto não houver
  nenhum superusuário ativo**. Sem os dois iguais, ninguém é promovido. Depois que existe um, remover o perfil de uma conta não a
  faz voltar sozinha.
- Conceder e remover superusuário fica em `usuario_auditoria` (quem, quando, para quem).
- Ninguém altera o próprio acesso, e o último superusuário não sai (0004).
- **Recuperação:** se não sobrar nenhum superusuário ativo, gravar o e-mail de uma conta
  de confiança nos dois lugares e entrar de novo.

## Quem entra pelo grupo do Entra

Quem entra pela primeira vez sendo **membro do grupo do Entra do portal (`ENTRA_GRUPO_ID`) e não externo** recebe o perfil **Comum**. Convidado B2B e pessoa externa (claim `acct` = 1 ou `#EXT#` no UPN) continuam nascendo sem perfil, à espera de um superusuário. A regra só preenche o vazio: não troca perfil já concedido nem reativa conta desativada, e vale também para quem foi pré-cadastrado sem perfil. Precisa que o app registrado no Entra emita a claim `groups` no `id_token` (item de infraestrutura).

## 8. O perfil pelo grupo do Entra (`PERFIS_PELO_ENTRA`, etapa GRP enxuta)

Desligado (padrão), vale tudo o que está acima. Ligado, **a equipe do Entra e da infraestrutura
decide quem está em cada grupo; o portal só lê o grupo do token no login**:

- A claim `groups` do `id_token` é comparada com `ENTRA_GRUPO_SUPERUSUARIO_ID`,
  `ENTRA_GRUPO_OWNER_ID` e `ENTRA_GRUPO_COMUM_ID`. O maior grupo vence: Superusuário, depois
  Owner, depois Comum. O perfil é gravado na conta (`papel_id`; `papel_concedido_por` nulo
  quer dizer "veio do grupo") pela função `aplicar_perfil_do_grupo` (0055).
- Quem não está em nenhum dos três grupos **não tem acesso**: o login é `negado_sem_papel` e a
  tela diz que a pessoa peça ao TI (código `sem_grupo_do_portal`). O token sem a claim `groups`
  (overage, `_claim_names` ou `hasgroups`) é tratado igual. O App Registration deve emitir só
  os grupos atribuídos ao aplicativo (`groupMembershipClaims = ApplicationGroup`); `docs/DEPLOY.md`.
- Quem está no grupo entra: o login também limpa o prazo (`acesso_expira_em`) e a marca de externo que uma concessão antiga deixou, e o grupo vale como única fonte de acesso.
- Sair do grupo tira o perfil e **guarda o escopo**: quem volta ao grupo segue restrito às torres de antes. Só a conta que nunca teve perfil entra com o alcance total.
- Quando o perfil muda no login, as sessões abertas da conta são encerradas (a mesma coluna
  `sessoes_validas_desde` do logout): o cookie antigo é 401.
- **Revogação no próximo login.** Quem sai do grupo mantém o perfil até entrar de novo, no
  máximo a duração da sessão (8 horas). Não há Graph nem releitura.
- Na tela de Acessos o perfil é só leitura: o `PUT /api/acessos/{id}` que muda, dá ou tira o
  perfil é 409 "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."
  Escopo e situação (ativar, desativar) seguem como antes.
- Auditoria: a troca de `papel_id` cai em `usuario_auditoria` (autor nulo, `origem` = quem
  executou) e o login em `acesso_log`.
- Com o modo ligado, `SUPERUSUARIO_INICIAL_EMAIL` e o grupo do portal (`ENTRA_GRUPO_ID`) não
  dão perfil.
- **Fora do escopo, por decisão do dono do produto (a infraestrutura responde):** classificar
  convidado ou parceiro, `DOMINIOS_DA_AEGEA`, concessão manual com prazo no modo ligado,
  proteção do último superusuário e prévia do que o modo faria.

## 7. Inventário de Agentes de IA

Os três perfis do pacote (`inventario-ia/01-contexto-e-escopo.md`) viram bandeiras, decididas na
IA-D6 de `PENDENCIAS.md`. Agente não é ativo: não há owner de agente, e o responsável de um agente
não ganha permissão nenhuma no portal.

| Perfil do pacote | Bandeira | Quem tem | O que faz |
|---|---|---|---|
| Leitura | `le_inventario` | comum e superusuário | visão geral, temas, lista, exportação, ficha (com o e-mail do responsável) e alertas |
| Governança | `governa_agentes_ia` (0040) | superusuário | atribuir responsável, pedir revisão, marcar e desfazer a desativação |
| Administração | `importa_agentes_ia` (0040) | superusuário | página Arquivos: enviar, confirmar, cancelar, reativar e histórico (o original não se baixa, IA-D15) |

A rota confere a bandeira no servidor; o front só esconde o que a bandeira não deixa. O consumo
por pessoa não sai em rota nenhuma, nem para o superusuário.
