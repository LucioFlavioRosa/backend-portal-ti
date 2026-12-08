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
  o ativo, se a pessoa é owner dele.
- **Cache de 5 minutos** da autorização, com as duas exceções de lá: prazo vale
  na hora, e revogação pela tela vale no ato.
- **CSRF** por dupla submissão (`X-CSRF-Token`, obtido em `/api/eu`).
- **Escopo de torre** (`usuario_escopo`) não vale mais: a tabela fica, sem uso. A
  **leitura** do inventário é aberta a todo perfil, porque o Impacto e o Mapa precisam
  do grafo inteiro.

## 2. Perfis: superusuário, comum e owner (0039)

| Quem | Como se chega | O que faz |
|---|---|---|
| **Superusuário** | concedido por outro superusuário; o primeiro vem de `SUPERUSUARIO_INICIAL_EMAIL` | vê e edita tudo: qualquer ativo, perguntas restritas, vocabulários, catálogo, radar, organização, acessos e perfis, importação da varredura |
| **Comum** | concedido; quem é do grupo do Entra (e não é externo) entra como Comum | só lê |
| **Owner** (não é perfil) | ser responsável técnico ou de negócio de um ativo **e** ter conta ligada (`pessoa.usuario_id`) | edita aquele ativo e registra ativos novos |

- **Owner é automático.** Não há tabela de owners nem perfil concedido: vem dos dois
  campos de responsável do ativo (no máximo dois owners por ativo). A ligação é pela
  conta, nunca pelo nome: responsável sem conta (nome em texto) não dá permissão, e um
  homônimo não é owner. Ser responsável nunca dá administração nem perfis.
- **Trocar os responsáveis** fica no histórico do ativo (quem, quando, antes e depois),
  pela trilha da 0011.
- **Quem registra** um ativo vira o responsável técnico (a pessoa do mesmo e-mail, ou uma
  nova ligada à conta), e portanto owner. Registra o superusuário ou quem já é owner de
  algum ativo.
- **Perguntas restritas:** só o superusuário (as 9 de `destino = 'restrita'`).
- **Selo:** aprova o owner que é o aprovador daquele ativo (o técnico dentro da TI, o de
  negócio fora dela) ou o superusuário.
- **Na dúvida, nega:** toda rota de escrita confere no servidor; sem perfil, conta
  desativada ou ativo sem responsável com conta, só o superusuário altera.

### 2.1 Escolher para o ativo × criar ou editar o que é global

O owner **escolhe**, para o próprio ativo, entradas que já existem (funções de negócio do
catálogo, tecnologias, torre, N2, pessoas). **Criar ou editar** a entrada global é só do
superusuário. O comum só lê.

| Escolher para o ativo (superusuário ou owner daquele ativo) | Criar ou editar global (só superusuário) |
|---|---|
| `PATCH /ativos/{id}/paisagem`: campos, responsáveis, torre e N2 já cadastrados | `/organizacao/*`: torres, N2, mover, remover, líder, business partners, pessoas, pessoas do diretório |
| `PUT /ativos/{id}/funcoes`, `/hospedagem`, `/tecnologias` (ligar), `/dependencias`, `/uso` | `POST`/`PATCH`/`DELETE /tecnologias`, pré-checagem; `PUT /tecnologias/{tid}/radar` |
| `PUT /ativos/{id}/respostas/{q}` (restrita: só superusuário), `POST .../evidencias` | `/acessos*`, `/acessos/papeis`, `/acessos/do-diretorio` |
| `POST .../classificacao`, `POST .../reclassificacoes`, `POST .../desativacao` | `/importacoes-da-varredura*` |
| divergência: resolução e correção; varredura: confirmação e descarte | `GET /identificadores` (o mapa de todos os ativos) |
| `POST`/`DELETE .../excecoes` (a exceção é registro do ativo) | |
| `GET`/`POST`/`DELETE .../identificadores` | |
| `POST .../selo`: o aprovador do ativo ou superusuário | |

O **registro** (`POST /ativos` e as pré-checagens `/registro/*`), as sugestões de pessoa e
os tipos de identificador ficam com o superusuário e quem é owner de algum ativo. As leituras, com todos.

## 3. As bandeiras de `papel`

O superusuário tem todas; o comum, só `le_inventario`. O código ainda lê as bandeiras (a
`administra_acessos` é a que diz "superusuário"); as de edição por ficha e por torre
ficam na tabela sem uso, porque a edição do ativo vem do owner.

## 4. Papéis antigos (0005 a 0036)

`leitura`, `responsavel`, `gestor_torre`, `levantamento`, `arquitetura`, `catalogo` e
`plataforma` ficam **inativos** (nenhuma linha se apaga). Na 0039, cada atribuição antiga
foi copiada para `papel_atribuicao_anterior` (papel, escopo de torres, quem e quando
concedeu) e a pessoa passou a Comum: **ninguém vira superusuário sozinho**, nem quem era
Plataforma. A restrição antiga das perguntas fica em `pergunta_restricao_anterior`.
`python -m app.comandos.relatorio_de_perfis` lista, só lendo o banco, cada pessoa com o
papel antigo, o perfil novo e de quantos ativos é owner, e conta os ativos sem
responsável com conta. Para voltar atrás: `scripts/reverter_0039.sql` (`docs/DEPLOY.md`).

## 5. Matriz de rotas

Rota por rota, a permissão está na coluna "Quem" de `API.md`, conferida por
`tests/test_permissoes_por_rota.py`: cada perfil chama todas as rotas, e cada rota de
um ativo é chamada pelo superusuário, pelo owner técnico, pelo owner de negócio, pelo
owner de outro ativo, pelo comum, pelo responsável sem conta e pelo homônimo.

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

## 7. Inventário de Agentes de IA

Os três perfis do pacote (`inventario-ia/01-contexto-e-escopo.md`) viram bandeiras, decididas na
IA-D6 de `PENDENCIAS.md`. Agente não é ativo: não há owner de agente, e o responsável de um agente
não ganha permissão nenhuma no portal.

| Perfil do pacote | Bandeira | Quem tem | O que faz |
|---|---|---|---|
| Leitura | `le_inventario` | comum e superusuário | visão geral, temas, lista, exportação, ficha (com o e-mail do responsável) e alertas |
| Governança | `governa_agentes_ia` (0040) | superusuário | atribuir responsável, pedir revisão, marcar e desfazer a desativação |
| Administração | `importa_agentes_ia` (0040) | superusuário | página Arquivos: enviar, confirmar, cancelar, reativar e histórico (com o SHA-256 e os metadados do original, que não se baixa) |

A rota confere a bandeira no servidor; o front só esconde o que a bandeira não deixa. O consumo
por pessoa não sai em rota nenhuma, nem para o superusuário.
