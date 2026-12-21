# Plano de entrega

**Um PR por etapa, com testes.** A ordem respeita as dependências: plataforma
→ vocabulário → regra pura → escrita → leitura → carga → deploy. Cada etapa
lista o que entra e o critério de pronto. Os cenários `A1`, `F6` etc. são os de
`PLANO-DE-TESTES.md`.

| # | Etapa | Entra | Pronto quando |
|---|---|---|---|
| 0 | **Esqueleto da plataforma** | cópia de `ARQUITETURA.md` §1.1–1.2; `main.py` só com acesso e `/api/saude`; migrations 0001 a 0005; Dockerfile; CI; compose com Postgres 17 e Azurite; os 5 ajustes da infra | testes de plataforma verdes; `test_sem_segredo` e `test_app_insights_com_identidade` verdes; a imagem sobe e responde `/api/saude`; `AUTH_MOCK` funciona |
| 1 | **Vocabulário e estrutura** | 0006 dicionários; 0007 organização; 0008 capabilities; 0009 perguntas com o seed; `GET /api/dicionarios`, `/api/perguntas`, `/api/organizacao` | o seed bate com `referencias/perguntas.json` e `vocabularios.json` (teste compara); J9 |
| 2 | **Regra pura** | `dominio/`: `classificacao`, `funil`, `profundidade`, `perguntas` (aplicabilidade, dispensa, texto por gestão), `completude`, `derivados`, `nome_do_ativo`, `relogio`. **Sem banco, sem rota** | A1–A4, B1–B4, C5b, F4, I4, I3, C2 (parte de domínio); a revisão compara cada função com a do protótipo |
| 3 | **Registro e Camada 1** | 0010 ativo; 0011 histórico com gatilhos; rotas de registro (pré-checagens + `POST /api/ativos`), `GET /api/ativos/{id}`, `PATCH …/paisagem`, funções e hospedagem; `politica.py` | C1–C5, I1, I2, F9; matriz de permissões das rotas desta etapa; trilha de auditoria |
| 4 | **Ficha: respostas** | 0012 (`resposta`, `evidencia`); `PUT …/respostas/{q}`; derivados gravados e reaplicados; evidências no Blob | J1–J8, `test_derivado_nao_sobrescreve`, `test_evidencia_no_blob` |
| 5 | **Dependências e impacto** | 0014; `PUT …/dependencias`; `GET /api/impacto/{id}`; `ativo_impacto_funcao`; ligações que nascem de resposta (`a3`, `s4`), que precisam das tabelas da 0014 | D1, D2, D3, G5, G6 (com ciclo) |
| 6 | **Catálogo** | 0015; rotas de tecnologia, radar, ligação a ativo e exceção; situação de suporte; proposta de radar | E1–E8, I7, F2, F3, K2 |
| 7 | **Divergências e selo** | 0016; cálculo das divergências (§8); resolução e correção; selo (aprovar, estado, quebras) | F5, F6, E9, I6, `test_divergencia_reabre` |
| 8 | **Fila e reclassificação** | 0017; fila; concluir a classificação; pedir e decidir a reclassificação | I5, F7, F8, `test_quem_pede_nao_decide`, I8 (parte de reclassificação) |
| 9 | **Leituras** | `filtros_sql` + `obter_recorte`; Início, Capabilities, Tech for Business, Tech for Tech (três visões), Avaliação, busca | G1–G4, G7, K1, H2, H3, H5; **uma consulta por tela**, sem N+1 (teste conta as consultas); teste de carga com 200 usuários virtuais (spec §12) |
| 10 | ~~Carga inicial~~ | **Fora do plano:** o banco não recebe dado de negócio (`docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` §4) | — |
| 11 | **Deploy na infra** | imagem no ACR; `terraform apply` com `imagem_back`; job `caj-migracoes`; primeiro administrador; `docs/DEPLOY.md` | `/api/saude` responde pelo front; login pelo Entra; um registro de ponta a ponta em homologação; nenhum segredo em variável (conferido no portal do Azure) |

## Inventário de Agentes de IA

Um PR por etapa, cada um a partir da `main` atualizada, sem empilhar: a etapa só começa com as
que ela pede já mescladas e o CI da `main` verde. Especificação em `inventario-ia/`; critérios
CA-xx em `PLANO-DE-TESTES.md` §3.16; decisões e divergências em `PENDENCIAS.md` (IA-D, IA-V).

| # | Etapa | Entra | Pronto quando | Depende de |
|---|---|---|---|---|
| IA-0 | **Pacote na base** | `docs/handoff/inventario-ia/`, fixtures em `tests/fixtures/inventario_ia/`, as ligações nos documentos, os critérios, estas etapas e as decisões. Sem código | os documentos conferidos; `ruff check .` e `quality-gates` verdes | — |
| IA-1 | **Banco** | 0040 (doze tabelas `ia_*`, três visões, índice da importação ativa, grants, bandeiras `governa_agentes_ia` e `importa_agentes_ia`); `banco/tabelas_inventario_ia.py` | `test_schema_bate_com_migration` verde; `ia_item` com as fixtures igual aos 11 itens de `esperado.json` | IA-0 |
| IA-2 | **Leitura dos arquivos** | `dominio/`, só biblioteca padrão: um motor de leitura e uma especificação de colunas por tipo; detecção pelo cabeçalho; validação dos nove tipos. Sem banco, sem rota | CA-02 a CA-04 com as fixtures; a saída bate com a de `parser_referencia.py` | IA-0 |
| IA-3 | **Importação ponta a ponta** | `blob.py` aceita CSV e HTML (texto, nunca servido inline) até 50 MB; casos de uso; rotas de envio, confirmação, cancelamento, reativação e histórico (sem download do original, IA-V13); retenção; teto do corpo da rota; os limites da `ia_limite` entram com `set_config(..., true)`, local à transação, para não passarem a outro pedido da mesma conexão; o `id` da importação nasce na aplicação, antes do insert, porque o caminho no Blob o leva e `blob_caminho` não muda depois | CA-01 a CA-10, CA-19 (rotas de importação, procurando na resposta o texto das instruções das fixtures) e CA-28; revisão defensiva | IA-1, IA-2 |
| IA-4 | **Painel** | `GET /painel`, `/painel/temas/{tema}`, `/consumo/detalhe` | CA-11 (blocos do painel), CA-17, CA-18 | IA-1 |
| IA-5 | **Itens e alertas** | `GET /itens` com filtros e ordenação, `/itens/filtros`, `/itens/exportacao`, `/itens/{chave}`, `/alertas` | CA-11 (lista), CA-14 (47 cliques), CA-16, CA-19; revisão defensiva | IA-4 |
| IA-6 | **Governança** | responsável, pedido de revisão, desativação, com versão otimista e histórico | CA-20 a CA-25; revisão defensiva | IA-5 |
| IA-7 | **Front: base e Arquivos** | rotas, menu, cliente gerado do OpenAPI do back, formatadores, tabela, paginação, página Arquivos, `location` do upload no nginx | testes de formato e da página Arquivos; CA-05 e CA-10 na tela | IA-6 |
| IA-8 | **Front: visão geral e temas** | três componentes de gráfico, visão geral, quatro temas, detalhe do consumo | destinos de clique (CA-14 na tela), CA-17 e CA-18 na tela, CA-27 | IA-7 |
| IA-9 | **Front: lista, ficha, alertas e ações** | lista com filtros na URL, ficha, alertas, diálogos das ações | CA-15, CA-17, CA-21 e CA-25 na tela, CA-27 | IA-7 |

A conferência com os exports reais (CA-12 e CA-13) é manual, feita pelo dono do produto em
ambiente de teste, e não usa este repositório para guardar dado real.

## Registro de ativo em fluxo único

Especificação em `registro-unico/`; critérios CA-201 a CA-216 em `PLANO-DE-TESTES.md` §3.17;
divergências e decisões em `PENDENCIAS.md` (série `RU-P`). O front tem as etapas RU-F1 a RU-F3, no
repositório dele, a partir do OpenAPI da RU-2.

**As três etapas são empilhadas**, ao contrário do "um PR a partir da `main` atualizada" do resto
deste plano: foram feitas na mesma rodada, sem mesclar uma antes da outra, e cada branch sai da
anterior. A ordem de abertura e de rebase está na RU-P1.

| # | Etapa | Entra | Pronto quando | Depende de |
|---|---|---|---|---|
| RU-0 | **Pacote na base** | `docs/handoff/registro-unico/`, esta seção, os critérios, as pendências `RU-P` e as ligações nos documentos. Sem código | os documentos conferidos; `ruff check .` e `quality-gates` verdes | — |
| RU-1 | **Contrato e regras** | campos opcionais em `RegistroDeAtivo` (paisagem, `respostas_da_ficha`, `ligacoes`, `sem_dados`) e as regras puras do corpo em `dominio/`, com teste sem banco | CA-211, CA-212, CA-213 | RU-0 |
| RU-2 | **Caso de uso e rota** | o registro completo numa transação, reaproveitando o miolo de `registrar`, `editar_paisagem`, `responder` e `salvar`; testes de permissão e de atomicidade; `API.md`, `REGRAS-DE-NEGOCIO.md`; o OpenAPI exportado para o front | CA-201 a CA-210, CA-212 a CA-216 | RU-1 |

## Varreduras brutas

Os arquivos da coleta do Databricks, da Azure, do Entra e do Illumio sobem como vieram e completam
os ativos já cadastrados (REGRAS §15.8). Um PR por etapa e por repositório, cada um a partir da
`main` atualizada; critérios CA-449 a CA-470 em `PLANO-DE-TESTES.md`. Migrations reservadas e
mescladas em ordem: 0061 (1A), 0062 (1B), 0063 (2), 0064 (3).

| # | Etapa | Entra | Pronto quando | Depende de |
|---|---|---|---|---|
| 1A | **Envio em partes** | 0061; `dominio/arquivo_bruto.py` (cabeçalho, partes, leitura em fluxo); `dominio/leitor_de_varredura.py` (o encaixe dos leitores e do casamento); `casos_de_uso/importar_varredura_bruta.py` (área do resultado, aplicadores); rotas `brutas`; teto próprio da parte. Sem dado de plataforma | CA-449 a CA-455 | — |
| 1B | **Casamento e uso por fonte** | 0062; o casador (`fabricar_casador`), a sugestão de identificador, o uso por fonte | CA-456 a CA-458 | — (mescla depois da 1A) |
| 2 | **Databricks** | 0063; leitores `dbx_*` e o aplicador dos detalhes com leitura/escrita | CA-459 a CA-462 | 1A e 1B |
| 3 | **Azure e Entra** | 0064; leitores `az_*` e `entra_*`, login | CA-463 a CA-466 | 1A e 1B |
| 4 | **Illumio** | leitor `illumio_trafego` | CA-467 a CA-470 | 1A e 1B |

Cada etapa de plataforma acrescenta uma linha em `leitor_de_varredura.LEITORES` e uma em
`importar_varredura_bruta.APLICADORES`; nenhuma mexe no fluxo das partes.
## Paralelismo com o front

O front já existe. Para não travar:

- **Na etapa 0**, publique o `openapi.json` (só fora de produção) e um
  `AUTH_MOCK` por papel, para o front trocar de perfil.
- **Na etapa 3**, a rota da ficha (`GET /api/ativos/{id}`) já devolve a forma
  final, mesmo com campos que só vão ganhar dado nas etapas 4–8 (vazios, não
  ausentes). A tela da ficha é a maior e a primeira a precisar estabilizar.
- **Em cada etapa**, reconcilie com o cliente HTTP do front (ver o aviso no topo
  de `API.md`). O nome que o front já usa e não viola regra fica; a mudança
  entra em `API.md` no mesmo PR.
