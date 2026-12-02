# CLAUDE.md — back-painel-tecnologia

API do Portal de TI / Mapa de Tecnologia da Aegea. Lê-se antes de qualquer
tarefa. A especificação está em `docs/handoff/`. O vocabulário está em
`CONTEXT.md`, e os nomes de lá valem para código, rota, tabela e mensagem.

@AGENTS.md

## Antes de escrever código

- Leia a seção da `docs/handoff/REGRAS-DE-NEGOCIO.md` que a tarefa toca e as
  rotas dela em `docs/handoff/API.md`.
- Se a especificação não decidir, **pare e pergunte**. Registre a pergunta em
  `docs/handoff/PENDENCIAS.md`. Não escolha um comportamento por conta própria.
- Uma etapa do `PLANO-DE-ENTREGA.md` é um PR. Não misture etapas.

## Camadas (conferido por `tests/test_as_camadas_sao_respeitadas.py`)

```
api/           rotas, contrato HTTP e permissão. Sem regra de negócio
esquemas/      modelos Pydantic de entrada e saída
casos_de_uso/  o que o sistema FAZ, um arquivo por operação, verbo do negócio
dominio/       regra pura: sem SQL, sem FastAPI, sem Azure. Testável sem subir nada
banco/         tabelas ORM, repositórios, consultas, sessão, migrations/*.sql
armazenamento/ Blob (anexos e evidências)
seguranca/     OIDC, sessão assinada, CSRF, limite de taxa, cabeçalhos, identidade Azure
comandos/      o que uma pessoa roda (`python -m app.comandos.<nome>`): carga e semeadores
```

A dependência corre num sentido só: `api → casos_de_uso → dominio`. `dominio`
não importa ninguém. `comandos` é ponto de entrada e pode importar qualquer
camada, mas nenhuma camada importa `comandos`.

## Regras do repositório

- **Python 3.12+, FastAPI, SQLAlchemy 2, Pydantic 2, psycopg2.** Não acrescente
  biblioteca sem perguntar. Se acrescentar, ela vai em `pyproject.toml` e no
  lock com hash (`requirements.txt`).
- **As migrations são SQL puro**, em `app/banco/migrations/NNNN_frase_que_explica.sql`.
  Elas são aplicadas em ordem alfabética pelo job `caj-migracoes` da infra
  (`scripts/migrar.py`) e controladas na tabela `migracao_aplicada`, que é do
  script: não a crie. Migration aplicada não se edita; corrige-se com outra.
  O ORM precisa bater com o DDL (`tests/test_schema_bate_com_migration.py`).
- **Toda migration nova que cria tabela** concede os direitos ao papel
  `painel_app` no mesmo arquivo. Só dê `delete` onde a regra permite apagar.
  A trilha de auditoria a aplicação não altera nem apaga.
- **Rotas declaram `SessaoDoPedido`**, nunca `Depends(obter_sessao)` cru. O
  commit precisa falhar antes de a resposta sair.
- **Erros saem do domínio** (`RegraViolada` → 422, `Conflito` → 409,
  `NaoEncontrado` → 404, `NaoAutorizado` → 403, `SessaoAusente` → 401). A mensagem é para gente e em
  português: diz o que fazer, não o que o banco disse.
- **Escrita concorrente usa versão otimista.** `PATCH` recebe `versao`; se ela
  estiver desatualizada, devolve 409.
- **Nada de segredo.** O Postgres recebe o token do Entra ID como senha, pelo
  evento `do_connect`. O Blob e o App Insights usam a identidade do contêiner.
  O SSO usa `client_assertion`. Nunca crie variável para senha, chave ou
  client secret.
- **Nenhuma resposta é inventada.** O servidor só grava resposta que uma pessoa
  deu, ou um *derivado* marcado com a sua origem (`REGRAS-DE-NEGOCIO.md` §6).
  Carga inicial grava origem `padrao` ou `carga`, nunca `declarada`.
- **Comentário registra decisão**, invariante ou consequência de mudar. Não
  narra o código.
- Nome de arquivo, função, tabela e coluna em português, sem acento, com o
  nome do `CONTEXT.md`.

## Testes

```bash
docker compose up -d          # Postgres local, com as migrations aplicadas
python -m pytest              # precisa do Postgres no ar
ruff check .
```

Toda regra do `dominio/` tem teste unitário sem banco. Toda rota tem teste de
permissão: quem pode, quem não pode e quem está fora do escopo. Os cenários do
`PLANO-DE-TESTES.md` são critério de aceite: um cenário sem teste é uma etapa
que não está pronta.

## Desenvolvimento local

`AUTH_MOCK=true` provisiona um usuário pelo mesmo caminho do SSO real; o padrão é
desligado. Para trocar de papel, mude `AUTH_MOCK_PERFIL` e reinicie. O Blob local é o
Azurite. Só `AMBIENTE` local declarado (`desenvolvimento`, `local`, `teste`) pula a
conferência de subida, e o mock exige que ele esteja escrito: qualquer outro valor, `hml` inclusive, recusa iniciar com mock ligado,
segredo ausente ou publicado, CORS aberto ou banco local.
