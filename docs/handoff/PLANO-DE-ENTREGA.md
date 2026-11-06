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
| 5 | **Dependências e impacto** | 0013; `PUT …/dependencias`; `GET /api/impacto/{id}`; `ativo_impacto_funcao`; ligações que nascem de resposta (`a3`, `s4`), que precisam das tabelas da 0013 | D1, D2, D3, G5, G6 (com ciclo) |
| 6 | **Catálogo** | 0014; rotas de tecnologia, radar, ligação a ativo e exceção; situação de suporte; proposta de radar | E1–E8, I7, F2, F3, K2 |
| 7 | **Divergências e selo** | 0015; cálculo das divergências (§8); resolução e correção; selo (aprovar, estado, quebras) | F5, F6, E9, I6, `test_divergencia_reabre` |
| 8 | **Fila e reclassificação** | 0016; fila; concluir a classificação; pedir e decidir a reclassificação | I5, F7, F8, `test_quem_pede_nao_decide`, I8 (parte de reclassificação) |
| 9 | **Leituras** | `filtros_sql` + `obter_recorte`; Início, Capabilities, Tech for Business, Tech for Tech (três visões), Avaliação, busca | G1–G4, G7, K1, H2, H3, H5; **uma consulta por tela**, sem N+1 (teste conta as consultas); teste de carga com 200 usuários virtuais (spec §12) |
| 10 | ~~Carga inicial~~ | **Fora do plano:** o banco não recebe dado de negócio (`docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` §4) | — |
| 11 | **Deploy na infra** | imagem no ACR; `terraform apply` com `imagem_back`; job `caj-migracoes`; primeiro administrador; `docs/DEPLOY.md` | `/api/saude` responde pelo front; login pelo Entra; um registro de ponta a ponta em homologação; nenhum segredo em variável (conferido no portal do Azure) |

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
