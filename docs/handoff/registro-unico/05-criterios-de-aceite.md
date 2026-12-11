# 05 · Critérios de aceite

Numerados `CA-<número>` (o `criterios.py` do kit só reconhece esse formato; o back já usa a série de dois
dígitos no Inventário de IA, por isso esta começa em 201). **Um critério sem teste é uma etapa que não está
pronta** (`CLAUDE.md`, "Testes"). Cada teste cita o CA no nome ou na docstring.

Cada etapa carrega no plano **só os critérios dela**. Back: CA-201 a CA-216. Front: CA-231 a CA-246.

## Back

| # | Critério | Etapa | Onde se prova |
|---|---|---|---|
| CA-201 | `POST /api/ativos` com todos os blocos novos grava o ativo, a paisagem, as respostas e as ligações; ler a ficha em seguida (`GET /api/ativos/{id}`) devolve tudo: N2, criticidade, tolerância, CMDB, link, responsável de negócio, respostas e ligações | RU-2 | back, com banco |
| CA-202 | **Atomicidade.** Em cada caso de falha (N2 de outra torre, criticidade fora do dicionário, URL com credencial, pergunta dispensada, pergunta restrita, valor fora das opções, ligação externa sem sentido, ligação com ativo inexistente), a resposta é 4xx e o banco fica **igual**: nenhum ativo, pessoa, resposta, dependência nem evento a mais (contagem de linhas antes e depois, em todas as tabelas tocadas) | RU-2 | back, com banco |
| CA-203 | **Compatibilidade.** O corpo de hoje, sem os blocos novos, produz o mesmo resultado de hoje, e os testes de registro que já existem passam **sem edição** | RU-2 | back, com banco |
| CA-204 | **Uma regra, uma frase.** Para o mesmo erro, o registro completo devolve o **mesmo** código e a **mesma** mensagem que o caso de uso individual (`editar_paisagem`, `responder`, `salvar`). Teste parametrizado que compara os dois | RU-2 | back, com banco |
| CA-205 | A natureza segue calculada pelo servidor: corpo com campo de natureza é recusado com a frase de hoje; a natureza gravada é a do funil | RU-2 | back, com banco |
| CA-206 | **Origens.** Resposta que a pessoa deu é gravada com origem `declarada` e a pessoa como autora; a triagem leva as origens de `origens_da_triagem`; criticidade informada não é sobrescrita por `reaplicar_derivados`; pergunta que não veio no corpo **não** vira resposta (a não ser derivado marcado com a origem) | RU-2 | back, com banco |
| CA-207 | **Permissões** (matriz de `PERFIS-E-PERMISSOES.md`): quem registra hoje registra completo; quem não pode registrar recebe 403; fora do escopo de torre, como hoje; responsável de negócio novo por perfil sem direito recebe 403 "escolha uma pessoa da lista". Há teste para quem pode, quem não pode e quem está fora do escopo (regra do `CLAUDE.md`) | RU-2 | back, com banco |
| CA-208 | Pergunta restrita no corpo, para perfil sem direito: 403 e **nada** gravado | RU-2 | back, com banco |
| CA-209 | **Selo e histórico.** O ativo nasce "Nunca aprovado"; não há evento de quebra de selo; existe o evento `registrado`. Os eventos de paisagem e de resposta que o registro completo acrescentar estão **listados e justificados** na pendência D-20 | RU-2 | back, com banco |
| CA-210 | **Convivência de ligações.** A resposta `s4 = SSO pelo Microsoft Entra ID` e as ligações de dados enviadas no mesmo corpo coexistem; nenhuma apaga a outra, em qualquer ordem das respostas | RU-2 | back, com banco |
| CA-211 | **Regras puras sem banco.** Toda regra nova de `dominio/` (conjunto de perguntas repetidas, `sem_dados` com ligações, montagem de origem e destino a partir do sentido, teto de linhas) tem teste unitário sem banco | RU-1 | back |
| CA-212 | **Camadas.** `tests/test_as_camadas_sao_respeitadas.py` verde; rota sem regra de negócio; caso de uso sem SQL fora de `banco/`; `dominio` não importa ninguém | RU-1, RU-2 | back |
| CA-213 | **Sem mudança de banco.** Nenhum arquivo em `app/banco/migrations/` novo ou alterado; `test_schema_bate_com_migration` verde | RU-1, RU-2 | back |
| CA-214 | **Contrato.** O OpenAPI (`/api/openapi.json`) mostra os campos novos com descrição em português e os nomes do `03-contrato-da-api.md`; `test_nomes_do_openapi` verde; o arquivo `saida-do-back\openapi.json` existe | RU-2 | back |
| CA-215 | **As pré-checagens não mudam.** `POST /api/registro/identificacao`, `/funil` e `/profundidade` têm contrato e testes iguais aos de hoje | RU-2 | back |
| CA-216 | **Documentação e gates.** `API.md`, `REGRAS-DE-NEGOCIO.md` (a seção do registro diz "um passo só"), `PLANO-DE-ENTREGA.md`, `PLANO-DE-TESTES.md` (seção nova com estes critérios), `PENDENCIAS.md` e `docs/historico.md` atualizados; `ruff check .`, `python -m pytest` e `quality-gates --base origin/main` verdes | todas | back |

## Front

| # | Critério | Etapa | Onde se prova |
|---|---|---|---|
| CA-231 | O botão "Registro de ativo" abre o modal único, de oito passos. O modal antigo **não** é mais aberto no modo `novo`; `confirmar` e `reclass` seguem iguais e os testes deles passam **sem mudar de comportamento** | RU-F3 | front (componente) |
| CA-232 | Cada passo mostra os campos, as opções e os textos de `02-mapa-de-campos.md`, com as opções vindas do back (dicionários, perguntas, organização, funções). Um teste por passo | RU-F2 | front (componente) |
| CA-233 | "N de M obrigatórias" é calculado e muda com as respostas; **Enviar** só habilita com tudo preenchido; pergunta dispensada some da contagem e a resposta dispensada **não vai** ao servidor | RU-F1 (regra), RU-F2 (tela) | front (unidade e componente) |
| CA-234 | Perguntas condicionais: `dentro = sim` mostra principal e fabricante; plataforma para automação, dados e low-code da área; componente sem funções obrigatórias, gestão `ti` e "sistemas que dependem"; produto digital quando o funil pede; "onde roda" herda quando deve | RU-F1, RU-F2 | front |
| CA-235 | A Revisão tem o banner, o painel declarado × calculado (Converge, Diverge, "Não sei → fila de classificação"), as respostas da triagem com "Ver em …" e os cartões por passo (Completo, "N faltando", Editar/Completar) | RU-F3 | front (componente) |
| CA-236 | **Enviar** faz **uma** chamada `POST /api/ativos` com o corpo do contrato; sucesso mostra "Ativo registrado.", fecha e navega para `/ativos/{id}`; não há duplo envio | RU-F3 | front (componente e e2e) |
| CA-237 | Erros 422, 409, 403 e 401 aparecem com a mensagem do servidor; o rascunho não se perde; o foco vai ao passo do erro quando há campo | RU-F3 | front (componente) |
| CA-238 | Responsável técnico é quem registra (campo fixo); líder da torre e owner são somente leitura, vindos da torre e do N2; responsável de negócio usa `CampoDePessoa`, e perfil sem direito só escolhe pessoa cadastrada | RU-F2 | front (componente) |
| CA-239 | Funções de negócio vêm do catálogo do back pelo `CampoFuncoesDeNegocio`; mínimo uma, menos no componente | RU-F2 | front (componente) |
| CA-240 | Linhas de Integrações viram as `ligacoes` do contrato (uma por sentido preenchido); "não troca dados" vira `sem_dados` e some com as linhas | RU-F1 (corpo), RU-F2 (tela) | front (unidade e componente) |
| CA-241 | **Vocabulário.** Nenhum texto novo usa "cadastro", "aplicação", "tipo" (para natureza) ou "capability" onde o `CONTEXT.md` manda "registro", "ativo", "natureza", "função de negócio" | todas | front (teste de texto ou revisão registrada) |
| CA-242 | **Acessibilidade.** Foco no título do passo, `aria-current="step"`, rótulos e erros ligados aos campos, navegação por teclado; `e2e/acessibilidade.spec.ts` cobre o modal novo | RU-F3 | front (e2e) |
| CA-243 | **Sem código morto.** O que só o modo `novo` usava foi removido; o gate "sem-uso" do `quality-gates` não acusa nada novo | RU-F3 | front |
| CA-244 | **Gates.** `pnpm test`, `pnpm lint`, `pnpm typecheck` e `quality-gates --base origin/main` verdes; `pnpm e2e` verde ou registrado como pendência do CI com o motivo | todas | front |
| CA-245 | **Documentação.** `frontend/docs/historico.md` (uma entrada por etapa), `frontend/docs/PENDENCIAS.md` (série F, números novos a partir do próximo livre) e a cópia da especificação em `frontend/docs/registro-unico/` | todas | front |
| CA-246 | **Contrato gerado.** `src/api/schema.d.ts` vem do OpenAPI da branch RU-2 do back; sem tipo escrito à mão que o schema já tenha. Se o OpenAPI não estiver disponível, o tipo à mão fica num único arquivo, com a pendência F-nn "trocar pelo schema gerado" | RU-F1 | front |
