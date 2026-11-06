# Etapa 1: vocabulário e estrutura

**Objetivo:** o banco ganha dicionários, capabilities e perguntas por migration, e a organização vazia com manutenção pela API; o front passa a ler isso e ganha as telas de organização e de acessos, sem as quais um ambiente vazio não é utilizável.

**Spec:** `docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` (§4, §5, §6, §7).

## Restrições

- Nenhum dado de negócio no banco: torres, N2, áreas e pessoas nascem vazias.
- Repositório público: sem nomes reais; o seed passa pela varredura antes do push.
- Migrations rodam em conta comum nos Postgres 15, 16 e 17, e concedem os próprios direitos.
- Um PR por repositório; o do front entra em `integracao/back-novo`. Revisão do Codex nos dois.

## Decisões sobre o que a especificação não fecha

| Decisão | Motivo | Custo se errado |
|---|---|---|
| `torre`, `n2`, `area` e `pessoa` ganham `versao`, `criado_em`, `criado_por`, `atualizado_em`; `PUT` exige `versao` | Convenção do §0 do modelo; o DDL do §3 é desenho | Colunas a mais |
| Nome único por índice: `lower(nome)` em `torre`; `(torre_id, lower(nome))` em `n2` | O `id` nasce do nome, e renomear não pode criar dois iguais | Recusa de nomes iguais em torres diferentes não ocorre: o índice é por torre |
| Duplicado é 409 (`gravar` levanta `Conflito`) | `API.md`: 409 é duplicado | Nenhum uso anterior de `gravar` |
| Só `select` para `painel_app` em dicionários, capabilities e perguntas | Mudam por migration; o §9 do modelo fala em "tudo", mas a escrita não tem rota | Conceder depois, numa migration |
| `termo_do_glossario` ganha `grupo` | O glossário é agrupado, e o modelo não diz onde guardar | Uma coluna |
| Motivo da dispensa vem da regra de `naWhy` do protótipo | `perguntas.json` traz só os códigos, e `motivo` é obrigatório | Texto a ajustar por migration |
| `i6` e `s7` em automação entram como dispensa, com o motivo do protótipo | §5.2 das regras: casos de automação | Nenhum |
| Metadados de camada (`titulo`, `who`, `por`) ficam para a etapa 3 | `GET /api/perguntas` já leva o número da camada; o §6 do modelo não tem tabela e nada os lê antes da ficha | Uma migration na etapa 3 |
| Torre inativa não é concedível | `torre_desconhecida` só conhece torre ativa | Nenhum |
| `pessoa.usuario_id` se liga pelo e-mail nos dois sentidos, e `/api/eu` devolve `pessoa_id` | §3 do modelo; é o contrato de `/api/eu` | Uma consulta indexada a mais em `/api/eu` |

## Parte A: back (branch `etapa-1/vocabulario-e-estrutura`)

1. **Seed comparado:** `tests/test_vocabulario_semeado.py` compara o banco com `referencias/*.json` (J9, H5). Migrations `0006`, `0008`, `0009`, geradas uma vez das referências e commitadas como SQL.
2. **Organização:** `0007` com índices de busca e `torre_desconhecida` redefinida. ORM. Volta o teste de escopo com torre real, adiado na etapa 0.
3. **Rotas de leitura:** `GET /api/dicionarios`, `/api/perguntas`, `/api/organizacao`, `/api/pessoas?q=`, com `le_inventario`.
4. **Manutenção:** `POST/PUT /api/organizacao/{torres,n2,areas,pessoas}` com `administra_dicionarios`, versão otimista e duplicado 409. Ligação de pessoa a usuário.
5. **Verificação:** suíte, ruff, migrations em conta comum nos três Postgres, `test_banco_nasce_sem_dados` com a lista nova, `API.md` atualizado, PR e Codex.

## Parte B: front (branch `etapa-1/vocabulario-e-organizacao`)

6. **Leitura:** schema regenerado; dicionários, perguntas, organização e glossário vindos da API.
7. **Tela de organização:** torres, N2, áreas e pessoas, com estado vazio e 409 tratados.
8. **Tela de acessos:** lista, concessão, situação e histórico. Só aparece com a bandeira.
9. **Dado real fixo:** revisar o que o levantamento apontar em `src` e `e2e`.
10. **Verificação:** tipos, lint, total de testes, e2e na imagem de produção, comparação com o protótipo, PR e Codex.

## Pronto da etapa

- Seed igual às referências; J9 e H5 verdes; 8 blocos, 24 grupos, 103 funções, 48 perguntas.
- Toda rota com teste de quem pode e quem não pode; um ambiente vazio permite cadastrar a organização e conceder acessos pela tela.
- Nenhum achado alto aberto na revisão do Codex, nos dois PRs.
