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

Com `PERFIS_PELO_ENTRA=true`, o "Como se chega" de cada perfil é o grupo do Entra (§8); a
tabela abaixo vale com o modo desligado, que é o padrão.

| Quem | Como se chega | O que faz |
|---|---|---|
| **Superusuário** | concedido por outro superusuário; o primeiro vem de `SUPERUSUARIO_INICIAL_EMAIL` | vê e edita tudo: qualquer ativo, perguntas restritas, vocabulários, catálogo, radar, organização, acessos e perfis, importação da varredura; troca o Owner de qualquer ativo |
| **Owner** (0047) | concedido pelo superusuário em Administração | registra ativos novos, como Owner deles, e edita e aprova o selo dos ativos de que é o Owner |
| **Comum** | concedido; quem é do grupo do Entra (e não é externo) entra como Comum | só lê |

- **Owner do ativo (P106).** É o usuário com o perfil Owner (bandeira
  `edita_ficha_propria`; o superusuário também a tem) cuja pessoa está no campo Owner do
  ativo (`ativo.owner_id`, ligado à conta pela `pessoa.usuario_id`). Um Owner por ativo. A
  ligação é pela conta, nunca pelo nome: Owner sem conta não dá permissão, e um homônimo
  não é Owner. A conta precisa estar em vigor (ativa, papel ativo, acesso não vencido:
  `banco/contas_de_owner.pode_ser_owner`). Quem perde o perfil perde a edição; o ativo
  mantém o `owner_id` e fica com o superusuário até ele trocar. Não há tabela de owners: o
  perfil mais o campo bastam.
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
  superusuário escolhe o Owner na lista de Owners (`GET /api/pessoas/owners`), e pode
  escolher a si. O técnico e o negócio não se preenchem sozinhos. Depois do registro, só o
  superusuário troca o Owner.
- **Transição.** Nada muda sozinho nos ativos que já existem. Em Administração, a lista
  "Quem pode virar Owner" (`GET /api/acessos/sugestoes-de-owner`) mostra quem tem conta em
  vigor, é técnico, negócio ou já está no campo Owner de algum ativo e ainda não tem o
  perfil. O superusuário dá o perfil (`PUT /api/acessos/{id}`), e os ativos em que a pessoa
  já está no campo Owner passam a ser dela na hora; para os ativos em que ela é técnico ou
  negócio, ele a torna Owner dos que marcar (`PUT /api/acessos/{id}/ativos-do-owner`).
- **Perguntas restritas:** só o superusuário (as 9 de `destino = 'restrita'`).
- **Selo:** aprova o Owner do ativo com o perfil, dentro ou fora da TI, ou o superusuário,
  como contingência (P106, P107).
- **Na dúvida, nega:** toda rota de escrita confere no servidor; sem perfil, conta
  desativada ou ativo sem Owner com o perfil, só o superusuário altera.

### 2.1 Escolher para o ativo × criar ou editar o que é global

O Owner **escolhe**, para o próprio ativo, entradas que já existem (funções de negócio do
catálogo, tecnologias, torre, N2, pessoas). **Criar ou editar** a entrada global é só do
superusuário. O comum só lê.

| Escolher para o ativo (superusuário ou o Owner daquele ativo) | Criar ou editar global (só superusuário) |
|---|---|
| `PATCH /ativos/{id}/paisagem`: campos, responsáveis, torre e N2 já cadastrados (o Owner, só o superusuário troca) | `/organizacao/*`: torres, N2, mover, remover, líder, business partners, pessoas, pessoas do diretório |
| `PUT /ativos/{id}/funcoes`, `/hospedagem`, `/tecnologias` (ligar), `/dependencias`, `/uso` | `POST`/`PATCH`/`DELETE /tecnologias`, pré-checagem; `PUT /tecnologias/{tid}/radar` |
| `PUT /ativos/{id}/respostas/{q}` (restrita: só superusuário), `POST .../evidencias` | `/acessos*`, `/acessos/papeis`, `/acessos/do-diretorio` |
| `POST .../classificacao`, `POST .../reclassificacoes`, `POST .../desativacao` | `/importacoes-da-varredura*` |
| divergência: resolução e correção; varredura: confirmação e descarte | `GET /identificadores` (o mapa de todos os ativos) |
| `POST`/`DELETE .../excecoes` (a exceção é registro do ativo) | |
| `GET`/`POST`/`DELETE .../identificadores` | |
| `POST .../selo`: o Owner do ativo ou superusuário | |

O **registro** (`POST /ativos` e as pré-checagens `/registro/*`), as sugestões de pessoa, a
lista de Owners e os tipos de identificador ficam com o superusuário e o perfil Owner
(bandeira `registra_ativo`). As leituras, com todos.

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

Quem entra pela primeira vez sendo **membro do grupo do Entra do portal (`ENTRA_GRUPO_ID`) e não externo** recebe o perfil **Comum**. Convidado B2B e pessoa externa (claim `acct` = 1 ou `#EXT#` no UPN) continuam nascendo sem perfil, à espera de um superusuário. A regra só preenche o vazio: não troca perfil já concedido nem reativa conta desativada, e vale também para quem foi pré-cadastrado sem perfil. Precisa que o app registrado no Entra emita a claim `groups` no `id_token` (item de infraestrutura). Com `PERFIS_PELO_ENTRA=true`, esta regra dá lugar à do §8.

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

## 8. O perfil vem do grupo do Entra (etapa GRP, P113)

Com `PERFIS_PELO_ENTRA=true` (padrão `false`, A1), **quem manda no perfil é o Entra**. A
tela de Acessos só mostra o perfil e de qual grupo ele veio.

- **Grupos:** `ENTRA_GRUPO_SUPERUSUARIO_ID`, `ENTRA_GRUPO_OWNER_ID` e
  `ENTRA_GRUPO_COMUM_ID` (sem este, vale o `ENTRA_GRUPO_ID`). O maior perfil vence:
  Superusuário > Owner > Comum. Quem não está em nenhum entra no SSO, mas fica sem perfil e
  é recusado com `negado_sem_papel` (CA-290).
- **A cada login** o perfil do grupo é aplicado, e não só no primeiro.
  `SUPERUSUARIO_INICIAL_EMAIL` deixa de valer (A4); com o modo desligado, continua valendo
  para recuperação.
- **A cada 5 minutos** (`AUTORIZACAO_CACHE_SEGUNDOS`, no máximo 300 com o modo ligado):
  quando o cache de autorização vence, o back reaplica o perfil pela mesma regra do login.
  Os membros de cada um dos três grupos vêm da Graph
  (`/groups/{id}/transitiveMembers/microsoft.graph.user`, permissão `GroupMember.Read.All`
  e só ela) e ficam guardados no processo por até 5 minutos: uma leitura por grupo, não uma
  por pedido. Quem sai do grupo, ou é apagado do Entra, perde o perfil sem novo login, e a
  troca fica em `usuario_auditoria`, sem autor (CA-291); quem entra num grupo ganha o
  perfil. Se a Graph cai, vale o último perfil e o caso fica no log (A2, CA-296); membro
  sem `id` válido ou página que falha tornam a lista toda indisponível, e a falha fica
  guardada por 30 segundos. A entrada do cache de autorização não vive mais que a lista de
  que veio: da saída do grupo à perda do perfil passam no máximo 300 segundos, somadas as
  duas idades. A Graph é lida antes de abrir a transação do pedido.
- **Overage:** token sem `groups` e com `_claim_names.groups` (mais de ~200 grupos): os
  grupos vêm da Graph; com ela fora, vale o último perfil, e a classificação de convidado
  é gravada mesmo assim (CA-296).
- **Quem é interno:** só a conta com e-mail de domínio de `DOMINIOS_DA_AEGEA` (obrigatório
  com o modo ligado) e sem marca de convidado no token (`acct` = 1 ou `#EXT#` no UPN). Todas
  as outras são convidadas; o que não se sabe nunca vira interno. A regra é uma só, do
  domínio, e vale no login, na releitura e no `PUT`. O login grava o resultado em
  `usuario.convidado`, que a aplicação não insere nem muda (só a função da 0052).
  `usuario.externo` continua sendo o acesso dado pela tela, com prazo.
- **Conta não classificada** (`convidado` nulo: existia antes do modo e ainda não entrou
  com ele): o grupo não lhe dá nem tira nada, a releitura deixa o perfil como está e
  registra no log, e o `PUT` é 409 "A pessoa precisa entrar uma vez para o portal saber se
  é convidada.". A 0052 já marca como convidada a conta com acesso externo ou `#EXT#` no
  e-mail; as outras esperam o próximo login.
- **Quem segue o grupo** (o interno e o convidado parceiro): o grupo decide, seja qual for o
  `papel_concedido_por`; o perfil dado à mão antes (legado) é trocado, e o prazo e o
  `externo` saem junto. Só o convidado de domínio que não é parceiro guarda perfil dado à
  mão, e só com prazo; o legado sem prazo sai.
- **Externo:** o convidado de domínio de `DOMINIOS_DE_PARCEIROS` segue o grupo, sem prazo
  (A5); se tinha acesso dado pela tela, o grupo passa a mandar. O de outro domínio segue o
  fluxo manual: o superusuário concede Owner ou Comum, com `externo: true` e prazo, pela
  tela (o único `PUT /api/acessos/{id}` aceito com o modo ligado, além de revogar esse
  acesso). Superusuário por esse fluxo é 422; conta interna é 409, mesmo pedindo
  `externo: true`. Se o domínio sai da lista, o convidado perde o perfil que veio do grupo
  no próximo login ou releitura; o dado pela tela fica. A lista de domínios vem do cliente
  (D1); vazia, todo convidado é manual (CA-293).
- **Tela de Acessos:** mudar o perfil é 409 "O perfil vem do grupo do Entra: peça a mudança
  a quem administra o Entra." (CA-292). Desativar e reativar a conta continuam valendo.
  `GET /api/acessos` traz `origem_do_perfil` (`grupo` quando a conta segue o grupo e o
  perfil não tem autor de concessão; `portal` quando foi dado pela tela, inclusive o legado;
  `sistema` sem autor quando o grupo não decide, como a conta não classificada),
  `grupo_do_perfil`, `convidado` (nulo: não classificada) e `pode_editar_perfil` (a mesma
  regra do `PUT`: só o convidado classificado de domínio que não é parceiro);
  `GET /api/eu` traz `perfis_pelo_entra`. O `PUT` confere a classificação com a conta
  travada (`for update`). "Quem pode virar Owner" (`GET /api/acessos/sugestoes-de-owner`)
  traz também, com o modo ligado, quem já tem o perfil Owner e responde por ativos de que
  ainda não é a Owner. Marcar os ativos do Owner continua igual.
- **Último superusuário (A3, CA-295):** o grupo nunca rebaixa o último superusuário em
  vigor (conta ativa, perfil ativo, acesso não vencido). O perfil fica, o log registra, e o
  Histórico da pessoa na tela de Acessos ganha uma linha `perfil_do_grupo_retido` por
  episódio: não se repete enquanto o perfil não mudar desde a última retenção. O log avisa
  a cada vez que o banco mantém o perfil.
- **Escrita:** pela função `aplicar_perfil_do_grupo` (0052, dona `painel_concessao`, só o
  `painel_app` executa). Espera o cadeado dos administradores, trava a conta e confere que
  ela é a mesma sobre a qual a decisão foi tomada (classificação e e-mail); se mudou, não
  faz nada e devolve `obsoleta`, e a próxima releitura decide de novo. Não reativa conta
  desativada nem mexe no acesso com prazo dado pela tela a quem não segue o grupo.
- **IA (A6):** `importa_agentes_ia` e `governa_agentes_ia` continuam com o superusuário.
- **Mudou a decisão da OWN (13/12):** "o Owner é um papel que o superusuário atribui" passa
  a "o Owner é quem está no grupo Owner do Entra", a pedido do cliente. Ligar o Owner aos
  ativos continua igual (pela pessoa do mesmo e-mail e pelo `owner_id`).
