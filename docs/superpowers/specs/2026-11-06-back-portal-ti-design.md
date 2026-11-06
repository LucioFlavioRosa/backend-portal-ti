# Back do Portal de TI, com o front adaptado a ele

**Data:** 06/11/2026.

**Fontes:** pacote `back-painel-tecnologia-handoff`, `infra-painel-tecnologia`, `back-reputacional` (commit `1381092`) e `Portal_TI_Peers`.

Este documento registra só o que **muda ou completa** o pacote de handoff. Tudo o que não aparece aqui segue o pacote como está. Em caso de conflito, vale este documento, e o arquivo do pacote é corrigido no PR da etapa 0.

## 1. Objetivo

Construir a API FastAPI do Portal de TI / Mapa de Tecnologia no repositório `LucioFlavioRosa/backend-portal-ti`, usando a plataforma do `back-reputacional`, e adaptar o front `Portal_TI_Peers` para consumi-la na infra de Azure Container Apps.

O pacote chama o repositório de `back-painel-tecnologia`; o nome real é `backend-portal-ti`.

## 2. Decisões

| # | Decisão | Consequência |
|---|---|---|
| D1 | O contrato é o `API.md` | O back segue a especificação; rota que uma tela precisa e o `API.md` não tem entra nele no mesmo PR |
| D2 | A adaptação do front é parte deste trabalho | Cada etapa do back tem um par no front (§7) |
| D3 | O banco não recebe dado de negócio | A carga inicial sai do plano (§4) |
| D4 | Papéis, dicionários, 48 perguntas e o mapa de 103 funções entram por migration; a organização fica vazia | §4 |
| D5 | Dados sintéticos só no banco local | `semear_desenvolvimento`, que recusa rodar fora do ambiente local (§6) |
| D6 | As migrations são renumeradas pela ordem de entrega | §5 |
| D7 | O repositório continua público, sem dados reais | Lista de arquivos excluídos na §8 |
| D8 | O `back-reputacional` é a base de plataforma | O back `portal.modules.*`, de onde saiu o `schema.d.ts` do front, não é usado |

| D9 | A plataforma atende **200 pessoas em paralelo no pico** | §12 |
| D10 | Toda etapa usa as skills de domínio, Postgres, FastAPI e UI/UX e passa pela revisão do Codex | Onde a skill e o `CLAUDE.md` divergem (SQLModel, uv), vale o `CLAUDE.md` |

## 3. Correções à lista de cópia (`ARQUITETURA.md` §1)

A lista existe inteira no `back-reputacional`, mas precisa destes ajustes:

- **Adaptar, não copiar como está:** `dominio/identidade.py` e `api/acesso.py` (portais, `mercado_lancado`), e os testes `test_papel_restrito`, `test_arquivo_no_blob`, `test_autorizacao`, `test_administrar_acessos`, `test_acesso_http`.
- **Também levar para o estado final:** a `0006_concessao_de_acesso` (função `conceder_acesso`), além do que `0087`, `0088` e `0095` mudaram nas tabelas de acesso. As bandeiras `acessa_*` e as demais do CRM saem do `papel`.
- **Copiar também:** o que os testes de plataforma importam de outros testes (`tests/test_e2e_postgres.py`, adaptado, sem o que for do CRM).
- **`politica.py`:** é reescrito do zero, o que corta a dependência de `interacao`, `recorte`, `periodo` e `frentes`.
- **`identidade_azure.py`:** vale a versão do `back-reputacional`, não a cópia em `ajustes/` da infra.
- **Segredo do SSO:** vale o `ARQUITETURA.md` (sem nenhum caminho de `client_secret`), que é mais estrito que o `AJUSTES.md`, itens 3 e 4. Em produção, a subida é recusada se `ENTRA_CLIENT_SECRET` aparecer no ambiente.
- **`azure-pipelines.yml`:** entra inativo até a etapa 11, porque no reputacional o merge já implanta.

## 4. O que existe no banco depois das migrations

| Conteúdo | Situação |
|---|---|
| 7 papéis, dicionários (§2 do `MODELO-DE-DADOS.md`), 48 perguntas com dispensas e variantes, `provedor_por_resposta` | Preenchidos por migration |
| Mapa de capabilities: 8 blocos, 24 grupos, 103 funções | Preenchido por migration, de `mapa-de-capabilities.json` |
| `usuario` | Criado no primeiro login pelo SSO; o primeiro administrador recebe o papel por comando manual (`PERFIS-E-PERMISSOES.md` §6) |
| Torres, N2, áreas, pessoas | **Vazios**; cadastrados pela tela de organização |
| Ativos, triagens, respostas, evidências, dependências, tecnologias, exceções, selos, pedidos, históricos | **Vazios** |

**Ordem de uso num ambiente novo:** o administrador entra, concede os papéis e cadastra áreas, torres, N2 e pessoas; só depois alguém consegue registrar um ativo, porque o registro exige ao menos uma área usuária. Por isso as telas de organização e acessos vêm cedo (§7).

**Efeitos das tabelas vazias:**

- **`provedor_por_resposta`:** se o ativo provedor (`microsoft-entraid`, `active-directory`, `microsoft-power-platform`) não existir, a resposta é gravada e a ligação não é criada, sem erro. Quando ele for registrado, o `codigo` gerado precisa coincidir com o do mapa. Como recalcular as respostas já dadas fica como **pendência nova**; o provisório é recalcular ao salvar a resposta de novo.
- **`codigo` do ativo:** sem carga, ele é sempre gerado do nome pela aplicação (slug único).
- **Regras sem uso por enquanto:** a divergência `tol-q2` (§8.4 das regras), `respostas_q2` e as origens `padrao` e `carga`. As colunas e a função ficam, com teste sintético, e isso é registrado em `PENDENCIAS.md`.
- **Pendências suspensas:** P5, P9 e os problemas da carga: triagem `declarada` e origem `exemplo` de um ativo de exemplo, fonte vazia de uma tecnologia, radar vazio em 2 tecnologias, `gestao_confirmada = true` em 145 ativos e campos sem destino (`vinculos_de_funcao`, `bp`, `observacao`, `validado`). Voltam se a carga voltar.

## 5. Migrations

Substitui `MODELO-DE-DADOS.md` §1. Toda migration concede os próprios direitos; nenhuma é reeditada entre etapas.

| Arquivo | Conteúdo | Etapa | Antigo |
|---|---|---|---|
| `0001_extensoes_e_acesso` | extensões, `papel`, `usuario`, `usuario_escopo`, `acesso_log` | 0 | 0001 |
| `0002_auditoria_de_acesso` | `painel_auditoria`, `usuario_auditoria`, gatilhos | 0 | 0002 |
| `0003_papel_da_aplicacao` | `painel_app` e direitos de 0001 e 0002 | 0 | 0013 |
| `0004_ultimo_administrador` | `conceder_acesso` já com a proteção do último administrador | 0 | 0014 |
| `0005_papeis_do_portal` | os 7 papéis | 0 | 0015 |
| `0006_dicionarios` | dicionários com valores | 1 | 0003 |
| `0007_organizacao` | `torre`, `n2`, `area`, `pessoa`, sem linhas | 1 | 0004 |
| `0008_capabilities` | blocos e funções, com as 103 | 1 | 0005 |
| `0009_perguntas` | `pergunta`, `pergunta_dispensa`, `pergunta_variante`, com as 48 | 1 | 0007 (parte) |
| `0010_ativo` | `ativo`, `ativo_area`, `ativo_hospedagem`, `ativo_funcao`, `triagem` | 3 | 0006 |
| `0011_historico` | `ativo_auditoria`, `ativo_evento`, função de gatilho e gatilhos das tabelas da 0010 | 3 | 0012 |
| `0012_respostas_e_evidencias` | `resposta`, `evidencia`, gatilho de `resposta` | 4 | 0007 (parte) |
| `0013_dependencias` | `dependencia`, `ativo_impacto_funcao`, `provedor_por_resposta`, gatilho de `dependencia` | 5 | 0008 |
| `0014_catalogo` | `tecnologia`, `ativo_tecnologia`, `excecao_de_tecnologia`, gatilho de `ativo_tecnologia` | 6 | 0009 |
| `0015_qualidade` | `divergencia_resolvida`, `selo_aprovacao`, `selo_quebra` | 7 | 0010 |
| `0016_reclassificacao` | `pedido_de_reclassificacao` | 8 | 0011 |

**Conflito resolvido entre a §1 das regras e o `MODELO-DE-DADOS.md` §5:** `nome_normalizado` vem da aplicação, não de coluna gerada, porque `unaccent` não está liberada na infra.

**Quebra do selo:** as etapas 3 e 4 ainda não têm `selo_quebra`. A gravação da quebra nas edições entra na etapa 7, junto da tabela, e os cenários F6 e E9 são cobertos lá.

## 6. Etapas do back e testes

Vale o `PLANO-DE-ENTREGA.md`, com estas mudanças:

- **Etapa 0:** recebe a `0005` (papéis), senão o `AUTH_MOCK` não funciona; publica o OpenAPI em `/api/openapi.json` fora de produção.
- **Etapa 1:** entram as migrations `0006` a `0009`; os papéis já vieram na etapa 0.
- **Etapa 3:** nasce o comando `semear_desenvolvimento`, que cresce a cada etapa. Ele recusa rodar com `AMBIENTE=producao` ou com banco fora do host local (com teste), e nenhum job de deploy o chama.
- **Etapa 10:** **sai do plano.** `carregar_inventario_inicial` não é construído, e o `CARGA-INICIAL.md` fica marcado como adiado.
- **Etapa 11:** mantém o número. O teste de ponta a ponta em homologação deixaria um ativo gravado; a forma de fazê-lo será combinada antes dessa etapa.

**Cenários afetados no `PLANO-DE-TESTES.md`:**

| Cenário | Mudança |
|---|---|
| A0, F1 | Viram testes sobre um conjunto sintético |
| G1–G4, G7, I5 | Usam fixture sintética com contagens próprias, sem 152, 41 e 21; continuam provando que as telas dão o mesmo número |
| D1, D2 | O provedor é criado pelo teste |
| H5 | Continua 8, 24 e 103, agora vindo da migration |
| `test_a_carga_nao_declara`, `test_carga_do_inventario` | Saem |
| `test_banco_nasce_sem_dados` | **Novo:** depois de todas as migrations, as tabelas da linha "Vazios" da §4 têm zero linhas |
| `test_semeador_so_local` | **Novo:** recusa ambiente de produção e host remoto |
| `test_repositorio_sem_dado_real` | **Novo:** nenhum arquivo da §8 entra no repositório |

## 7. Tarefas do front

Um PR no `Portal_TI_Peers` por etapa, com o `schema.d.ts` regenerado do novo back.

| Etapa | Tarefa |
|---|---|
| 0 | Sessão real: tirar `X-Papel`, `X-Usuario`, `X-Torre`; enviar `X-CSRF-Token`; 401 leva ao login; logout; 7 papéis; troca de papel só em desenvolvimento, via `AUTH_MOCK`. Erro lê `detalhe`. Imagem de produção: nginx na porta 80, proxy de `/api` com `API_UPSTREAM`, limite de 26 MB; o Dockerfile atual fica só para desenvolvimento |
| 1 | Dicionários, perguntas, organização, glossário. **Telas novas:** manutenção da organização e administração de acessos, necessárias para usar um ambiente vazio. Revisar os 24 arquivos com possível dado real fixo |
| 3 | Assistente de registro ligado às pré-checagens; ficha na forma final; **novo:** desativação |
| 4 | Salvamento por resposta, com versão e 409; **tela nova:** evidências |
| 5 | Edição de dependências e Impacto |
| 6 | Catálogo: cadastro, radar, ligação e exceção |
| 7 | Divergências uma a uma, correção e bloqueios do selo |
| 8 | Fila, pedido e decisão de reclassificação |
| 9 | Início, Capabilities, Tech for Business, Tech for Tech, Avaliação, busca; **tela nova:** Plataformas e módulos |
| 11 | Publicar a imagem; ponta a ponta com o Entra |

**Em todas as etapas:** estado vazio decente em cada tela tocada; regra duplicada no front é removida quando a rota existir (como `features/registro/perguntas.ts`); e2e criam os próprios dados.

**Pronto no front:** lint, tipos e testes verdes, conferindo o total de testes; e2e ajustados; telas comparadas com o protótipo v55; revisão do Codex.

### Mapa de rotas: o front de hoje → `API.md`

| Front hoje | `API.md` |
|---|---|
| `GET /api/resumo` | `GET /api/inicio` |
| `GET /api/ativos?status=` | `GET /api/ativos?situacao=` |
| `GET /api/ativos/{id}` e `GET /api/ativos/{id}/ficha` | `GET /api/ativos/{id}` |
| `PUT .../ficha/camada-1` | `PATCH .../paisagem`, `PUT .../funcoes`, `PUT .../hospedagem`, `PUT .../tecnologias` |
| `PUT .../ficha/camada/{n}` | `PUT .../respostas/{q}`, `PUT .../dependencias` |
| `POST /api/registro/prever` | `POST /api/registro/{identificacao,funil,profundidade}` |
| `POST .../classificacao/confirmar` | `POST .../classificacao` |
| `POST .../classificacao/reclassificar` | `POST .../reclassificacoes` |
| `POST /api/reclassificacoes/{ativo_id}/decidir` | `POST /api/reclassificacoes/{pid}/decisao` |
| `POST .../divergencias/resolver` | `POST .../divergencias/{did}/{resolucao,correcao}` |
| `POST .../selo/aprovar` | `POST .../selo` |
| `/api/organizacao/{arvore,agrupado}` | `GET /api/tech-for-business?agrupar=` |
| `GET /api/dependencias/ativo/{id}` | `GET /api/ativos/{id}/dependencias` |
| `/api/tecnologia/{onde,risco}` | `/api/tech-for-tech/{onde-roda,risco}` |
| `/api/catalogo/tecnologias` | `/api/tecnologias` |
| `POST`/`DELETE /api/catalogo/excecoes` | `POST`/`DELETE /api/ativos/{id}/excecoes` |
| `/api/catalogo/tipos`, `/api/referencias`, `/api/referencias/{chave}` | `/api/dicionarios`, `/api/perguntas` |

**Rotas a acrescentar ao `API.md`** porque a tela usa e o contrato não tem: `GET /api/tech-for-tech/padroes`, `GET /api/dependencias` e `GET /api/tecnologias/{tid}`.

**Identificador:** `{id}` é o uuid, como no `API.md`. As telas usam o id que a API devolve, sem depender de slug.

**Regras que existem só no front de hoje:** prazo máximo de 24 meses da exceção e quebra do selo quando quem corrige não é o aprovador. Não entram; vão para `PENDENCIAS.md` para decisão.

## 8. O que fica fora do repositório público

Ficam só na pasta local do handoff, e continuam sendo o gabarito de comportamento:

- `prototipo/prototipo-mapa-tecnologia_v55.html`;
- `referencias/carga-*.json`;
- `referencias/organizacao-n2.json`;
- `referencias/qa-do-prototipo.js`.

`referencias/vocabularios.json` entra **sem** `INFRA_CAT` e `BASE_SERVICES`, que descrevem o ambiente real da Aegea (produtos de segurança, datacenter) e não são dicionários do `MODELO-DE-DADOS.md` §2.

O que uma tela precisar dessas duas listas sai dos ativos cadastrados, não de lista fixa.

## 9. Fora de escopo agora

- Carga inicial e qualquer dado real.
- Exportação (`/api/exportacoes/inventario.xlsx`), até haver botão no front (T3).
- Integração com a CMDB, e-mail de aviso do selo e notificação de reclassificação (T2, P10, T7).

## 10. Pronto do projeto

- Etapas 0 a 9 e 11 entregues, back e front, com os cenários do plano de testes cobertos e sem achado alto do Codex.
- Nenhum segredo em variável, conferido no portal do Azure.
- No Azure: `/api/saude` responde pelo front, o login pelo Entra funciona e o banco contém só o que a §4 permite.

## 11. Sessão e entrega do front

- **Sem sessão é 401**, como no `API.md`. No `back-reputacional` era 403; o 403 fica para quem entrou e não tem permissão.
- **Todo erro sai com `detalhe`**, inclusive validação (422) e `HTTPException`, com `campo` quando houver.
- **Escopo de torre na etapa 0:** como a tabela `torre` só nasce na etapa 1, `conceder_acesso` recusa qualquer torre até lá.
- **Schema do front em duas partes:** o back da etapa 0 só tem acesso e saúde, então regenerar o `schema.d.ts` quebraria a compilação das telas. O atual vira `schema-legado.d.ts`, e o cliente usa os dois até a última tela migrar.
- **Branch de integração:** os PRs do front entram em `integracao/back-novo`, e não na `main`. Cada tela só funciona de novo quando a etapa dela chega, e a `main` só recebe tudo junto.
- **Dockerfile do front:** o de produção fica em `frontend/Dockerfile`, que é o que o `az acr build` da infra usa; o de desenvolvimento vira `Dockerfile.dev`.
- **Telas novas:** seguem os tokens e componentes do front e o protótipo v55, sem identidade visual nova.

## 12. 200 pessoas em paralelo

A infra atual é pequena para isso, e o número ainda não foi medido: back com 0,25 vCPU e 0,5 GiB, no máximo 2 réplicas e escala a zero; Postgres B1ms.

- **Etapa 0:** pool de conexões explícito, timeouts no banco, 503 com `Retry-After` quando o pool esgota, limite por IP que comporta o pico atrás de um NAT só e primeira medição com os mesmos limites de CPU e memória.
- **Etapa 9:** teste de carga com 200 usuários virtuais nas telas reais, com contagem de consultas por tela e `EXPLAIN` das mais usadas.
- **Etapa 11:** o mesmo teste no Azure. Mudar CPU, réplicas, réplica mínima ou SKU do banco é decisão do dono da infra, tomada com esses números.
- **Premissa da medição, a confirmar:** cada pessoa faz em média uma requisição a cada 3 segundos no pico, cerca de 67 por segundo. Meta proposta: p95 abaixo de 800 ms e menos de 1% de erro.

## 13. Riscos conhecidos

- **`terraform validate` nunca rodou** nessa infra; é o primeiro passo da etapa 11.
- **O App Registration depende da administração** do tenant, o que pode atrasar a etapa 11.
- **O front é de outro autor:** a `main` está sem proteção. Mudanças entram só por PR, e quem mescla ainda precisa ser combinado com o dono do repositório do front.
- **Contrato novo no front:** como a D1 troca rotas e formatos, a maior parte das telas é tocada. O risco é controlado pelos e2e e pela comparação com o protótipo.
