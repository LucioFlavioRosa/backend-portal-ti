# Estrutura editável no Tech for Business — plano

> Execução direta (escolhida pelo dono). Spec: `docs/superpowers/specs/2026-11-07-estrutura-editavel-design.md`.

**Objetivo:** o organograma do Tech for Business é editado na página; só o líder é fixo.

**Arquitetura:** torre e N2 ganham `ordem`; a torre ganha `business_partners`; nasce
`lider_da_ti`. Rotas novas em `api/organizacao.py`, regra em `casos_de_uso/manter_organizacao.py`.
A árvore sai de `ler_telas._arvore` com líder e ordem, e a chave da tela `org` leva o
carimbo da estrutura. No front, `Organograma` desenha líder, áreas e BPs, e ganha o
modo de edição.

## Restrições globais

- Repositório do back público: nenhum nome real em código, teste, doc ou PR.
- Banco nasce sem dado: nada semeado na migration além de definição.
- Toda rota nova: `administra_dicionarios`, `SessaoDoPedido`, teste de permissão, linha
  no `API.md` e, quando o #16 entrar na `main`, linha na `MATRIZ` de `test_permissoes_por_rota.py`.
- Migration nova concede direitos ao `painel_app` no mesmo arquivo; `delete` só em `torre` e `n2`.
- Commit só com suíte e ruff verdes. Cada correção com teste que falhou antes.

## Foco da revisão

1. Remover com ativo desativado, com N2 embaixo, com escopo concedido: 409 com a contagem.
2. Duas pessoas movendo ao mesmo tempo: a ordem não pode ficar com empate nem buraco que confunda.
3. A estrutura muda e a árvore muda no pedido seguinte, com o cache de 10 s ligado.
4. Criar dois BPs ao mesmo tempo sem grupo: um grupo só.
5. Grupo de BPs não se renomeia, não se remove, e não aparece como coluna comum.

## Tarefas

### 1. Migration 0018 e ORM (back)
- `0018_estrutura_editavel.sql`: `torre.ordem int not null default 0`,
  `torre.business_partners boolean not null default false` com índice único parcial,
  `n2.ordem int not null default 0`, tabela `lider_da_ti` (chave `boolean` fixa em `true`),
  grants (`select, insert, update` em `lider_da_ti`; `delete` em `torre` e `n2`).
- ORM em `tabelas_organizacao.py`. Prova: `test_schema_bate_com_migration.py` e
  `test_banco_nasce_sem_dados.py` verdes.

### 2. Casos de uso e rotas (back)
- `manter_organizacao`: `definir_lider`, `cadastrar_business_partner` (cria o grupo com
  `on conflict do nothing`), `mover_torre`, `mover_n2`, `remover_torre`, `remover_n2`;
  `consultar` com `lider`, `ordem`, `business_partners`, na ordem da página; novas torres
  e N2 entram no fim; `editar_torre` recusa renomear o grupo de BPs.
- Mover: trava as irmãs (`for update`, em ordem de id), renumera 1..n e troca com a vizinha.
- Rotas em `api/organizacao.py`; esquemas em `esquemas/organizacao.py`.
- Testes em `tests/test_estrutura_editavel.py` (vermelho antes de cada regra).

### 3. Árvore e carimbo (back)
- `Arvore.lider`, `TorreNaArvore.id`; BP com `bp=True` e `titulo="Business Partners"`;
  ordem por `ordem, nome`.
- `api/leituras.py`: chave `("negocio", "org", carimbo)`; carimbo numa consulta só.
- Teste: com `LEITURAS_CACHE_SEGUNDOS=10`, criar torre aparece no pedido seguinte.

### 4. Front: dados e desenho
- Regenerar `schema.d.ts`; hooks de escrita da estrutura (invalidam `organizacao` e a árvore).
- `Organograma`: líder no topo, colunas das áreas na ordem, BPs empilhados à direita.
- Unidade: ordem, líder ausente, BPs à direita.

### 5. Front: modo de edição
- Botão "Editar estrutura" com `bandeiras.administra_dicionarios`.
- Editar no lugar (nome e pessoa), mover, remover, adicionar área, equipe e BP; editar líder.
- A11y: botões com nome acessível, foco preservado após mover, erro do back em `role="alert"`.
- Unidade das ações; Administração › Torres e N2 aponta para a página.

### 6. e2e e fechamento
- e2e: cadastrar líder, área, equipe e BP; mover; remover vazia; recusa com sistema.
- Fotos da página; Codex revisa back e front; PRs.
