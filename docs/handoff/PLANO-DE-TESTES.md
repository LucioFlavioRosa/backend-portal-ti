# Plano de testes

Os 76 cenários da bateria de QA do protótipo
(`referencias/qa-do-prototipo.js`, resultado v55: 75 passam, 1 falha esperada)
viram **testes do back**. Os que são de tela ficam com o front e estão marcados.
O código de cada cenário no protótipo é o gabarito do comportamento.

Os nomes de arquivo seguem o back-reputacional: a frase do que se garante.

> **Sem carga:** valem as mudanças de `docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` §6. A0, F1, G1–G4, G7 e I5 usam
> dados sintéticos criados pelo teste, com contagens próprias; D1 e D2 criam o
> provedor; H5 vem da migration. Saem `test_a_carga_nao_declara` e
> `test_carga_do_inventario`. Entram `test_banco_nasce_sem_dados`,
> `test_semeador_so_local` e `test_repositorio_sem_dado_real`.

## 1. Tipos de teste

| Tipo | Onde | Precisa de banco |
|---|---|---|
| regra pura | `tests/test_<regra>.py` sobre `app/dominio/*` | não |
| caso de uso | contra o Postgres de teste (`painel_tecnologia_teste`, criado e migrado pela suíte) | sim |
| rota | `TestClient` com `AUTH_MOCK` por perfil: superusuário, owner do ativo, owner de outro, comum, responsável sem conta, homônimo | sim |
| propriedade | combinações exaustivas (2.400 do registro, 81 da triagem, 24 natureza × profundidade) | não |
| conferência da carga | carrega os JSONs de `referencias/` e confere os números | sim |
| plataforma | os testes copiados do back-reputacional (`ARQUITETURA.md` §1.1) | parte |

## 2. Os cenários, um a um

| QA | Cenário | Teste do back |
|---|---|---|
| A1 | 2.400 combinações → natureza da regra; 786 com "não sei" → fila | `test_a_natureza_sai_das_respostas.py` (propriedade, contra uma tabela-verdade escrita à parte, não contra a própria função) |
| A2 | toda classificação tem camada válida | `test_a_camada_de_arquitetura.py` |
| A3 | o funil nunca descarta a final | `test_o_funil_so_estreita.py` |
| A4 | o funil nunca cresce | `test_o_funil_so_estreita.py` |
| A0 | sem erro na carga | `test_carga_do_inventario.py`: o comando termina com a conferência batendo |
| B1 | 81 combinações → profundidade | `test_a_profundidade_pela_triagem.py` |
| B2 | ~~Básica = só Camada 1; Intermediária 13 gerais; Profunda 32~~ substituído pela §3.18 (P89): toda profundidade pede o mesmo, o do registro | `test_perguntas_aplicaveis.py` (contra o seed de `pergunta`) |
| B3 | `test_reclassificacao.py` (`test_ca447_corrigir_a_triagem_muda_so_aquela_resposta_e_resolve`, `test_divergencia_nao_aguarda_reclassificacao`, `test_ca447_a_opcao_de_triagem_diz_o_que_muda`) | a correção da triagem muda só a resposta apontada, num clique, e resolve a divergência (`via = correcao`) |
| B4, C5b | "não sei" conta como "não"; 4 "não sei" → Básica | `test_a_profundidade_pela_triagem.py`, isolado num teste com o nome da decisão para mudar junto com ela |
| C1 | sem nome, descrição e autor não registra | `test_registrar_ativo.py` (422; o autor vem da sessão e sem sessão é 401) |
| C2 | "SQL Server 2019" avisa e bloqueia; instância própria libera | `test_nome_que_parece_tecnologia.py` |
| C3 | nome parecido avisa | `test_registro_pre_checagem.py` |
| C4 | HTML é texto | `test_registrar_ativo.py`: grava e devolve a string intacta; nenhuma resposta da API contém HTML montado pelo servidor |
| C5 | "não sei" em quem construiu → registra e vai para a fila | `test_registrar_ativo.py` |
| C6 | fechar no meio não cria ativo | **front**; no back, `test_registrar_ativo.py` garante que só o `POST /api/ativos` cria, numa transação |
| D1 | Power Automate liga o robô à Power Platform e o Impacto mostra | `test_ligacoes_que_nascem_de_resposta.py` |
| D2 | trocar para UiPath desfaz | `test_ligacoes_que_nascem_de_resposta.py` |
| D3 | ~~na Básica, dependência entra no Impacto e não vira pendência~~ substituído pela §3.18 (P89, P90): a d2 e a d3 saíram, e o Impacto usa só o registro e a varredura | `test_perguntas_aplicaveis.py` + `test_simulacao_de_parada.py` |
| D9, E0, F0, G0, J0, K0 | sem erro de JavaScript | **front** |
| E1–E4 | validações do cadastro | `test_cadastrar_tecnologia.py` |
| E5, I7 | duplicado, inclusive com espaços e caixa | `test_cadastrar_tecnologia.py` + índice único |
| E6 | tentativa inválida não cria linha | `test_cadastrar_tecnologia.py` (conta antes e depois) |
| E7 | nome de ativo no catálogo avisa | `test_cadastrar_tecnologia.py` |
| E8 | cadastro válido sai com situação calculada e proposta de radar | `test_situacao_de_suporte.py`, `test_cadastrar_tecnologia.py` |
| E9 | mudar a data derruba o selo dos ativos | `test_selo.py`, com relógio injetado |
| F1 | as 163 fichas abrem | `test_carga_do_inventario.py`: `GET /api/ativos/{id}` 200 para todas |
| F2 | só SaaS não pede tecnologias | `test_camada_1.py` |
| F3 | módulo herda as tecnologias | `test_camada_1.py` |
| F4, I4 | ficha válida para as 24 combinações | `test_ficha_por_natureza_e_profundidade.py` (propriedade) |
| F5 | divergência aberta bloqueia o selo | `test_selo.py` (409) |
| F6 | aprovar e depois editar → verificar | `test_selo.py` |
| F7 | justificativa opcional, guardada no histórico | `test_reclassificacao.py` (`test_a_justificativa_e_opcional_e_vai_para_o_historico`) |
| F8 | reclassificar vale na hora, com quem, quando, antes e depois no histórico | `test_reclassificacao.py` (`test_reclassificar_vale_na_hora_e_aplica_tudo`, `test_o_historico_guarda_quem_quando_antes_e_depois`) |
| F9 | sem campo de natureza na ficha | `test_reclassificacao.py`: `PATCH /paisagem` com `natureza` → 422 |
| G1–G4 | Início = base = Tech for Business; fila; sem responsável | `test_uma_base_so.py` (152 / 41 / 21 na carga) |
| G5 | toda dependência de infra está na simulação | `test_simulacao_de_parada.py` |
| G6 | a simulação roda para todos, inclusive com ciclo | `test_simulacao_de_parada.py` |
| G8 | módulo e extensão param com o pai, em cadeia; o descontinuado não | `test_simulacao_de_parada.py` + `test_o_que_roda_dentro_para_junto.py` |
| G7 | filtro de torre vale em todas as leituras | `test_uma_base_so.py` |
| I1 | nome exato duplicado impedido | `test_registrar_ativo.py` (409), inclusive com dois pedidos simultâneos |
| I2 | 160 caracteres | `test_registrar_ativo.py` (o layout é do **front**) |
| I3 | nomes que citam linguagem não são tecnologia | `test_nome_que_parece_tecnologia.py` |
| I5 | concluir da fila tira dela e atualiza o Início | `test_concluir_classificacao.py` |
| I6 | pedido pendente bloqueia o selo | `test_selo.py` |
| **I8** | **perfis controlam selo, reclassificação e datas** | `test_permissoes_por_rota.py`: a matriz inteira de `API.md` × perfis, e cada rota de um ativo com owner de verdade. **Era a única falha do protótipo** |
| J1–J8 | reaproveitamento e derivados | `test_derivados.py` (cada linha da tabela §6.1 e §6.2) |
| J9 | `a1`, `m1`, `i3` não existem | `test_perguntas_aplicaveis.py` (o seed não as tem) |
| K1 | plataformas mostram módulos e extensões; módulo novo aparece no pai certo | `test_plataformas.py` |
| K2 | radar decidido recalcula o risco | `test_cadastrar_tecnologia.py` |
| H1 | telas sem rolagem lateral | **front** |
| H2, H3 | busca com sugestões; sem resultado → lista vazia | `test_busca.py` |
| H4 | glossário abre e fecha | **front**; o back serve o glossário em `/api/dicionarios` |
| H5 | blocos clicáveis no Mapa | `test_capabilities.py` (8 blocos, 24 grupos e 103 funções após a carga) |

## 3. Testes que o protótipo não tinha e o back precisa

| Teste | O que garante |
|---|---|
| `test_versao_otimista.py` | dois editores na mesma ficha: o segundo recebe 409 |
| `test_derivado_nao_sobrescreve.py` | resposta editada por pessoa nunca é trocada por derivado |
| `test_a_carga_nao_declara.py` | nenhuma triagem, gestão ou resposta da carga sai com origem `declarada` |
| `test_divergencia_reabre.py` | resolução vale para a assinatura; dado novo reabre; recusa de pedido reabre |
| `test_quem_pede_nao_decide.py` | pedido e decisão pela mesma pessoa → 409 |
| `test_escopo_da_torre.py` | escrita fora da torre → 403; leitura → 200 |
| `test_trilha_da_ficha.py` | todo `update` em `ativo` e `resposta` deixa linha em `ativo_auditoria`, e `painel_app` não consegue apagá-la |
| `test_evidencia_no_blob.py` | upload e download pela API, com permissão a cada pedido (Azurite) |
| `test_sem_segredo.py` | a configuração não tem campo de senha, chave ou client secret; em produção, `ENTRA_CLIENT_SECRET` presente → recusa subir |
| `test_app_insights_com_identidade.py` | com a string de autenticação Entra, o exportador recebe `credential` |
| `test_relogio.py` | selo, situação de suporte e exceção usam um relógio injetável (`dominio/relogio.py`), nunca `date.today()` solto |

### 3.1 Refinamento de campos, PR 1 (README de refinamento de campos, 16/11/2026)

| Bug | Teste | O que garante |
|---|---|---|
| B3 | `test_reclassificacao.py` (`..._a_divergencia_aguarda_a_arquitetura`, `test_divergencia_sem_pedido_nao_aguarda`, `test_a_opcao_de_triagem_diz_que_pede_reclassificacao`, `test_recusar_reabre_...`) | pedido pendente deixa a divergência aberta, "aguardando a Arquitetura" e contando na base; aprovado resolve; recusado segue aberta |
| B4 | `test_respostas_desconhecidas.py`; `test_registrar_ativo.py` (`test_o_motivo_da_fila_lista_todas_as_respostas_nao_sei`) | o aviso e o motivo da fila listam todas as respostas "Não sei", na ordem da tela, sem "a confirmar" repetido |
| B12 | `test_camada_1.py` (`test_a_ficha_descontinuada_diz_desde_quando`, `test_descontinuar_e_definitivo_nem_a_plataforma_reativa`, `test_quem_so_edita_nao_reativa_ativo_descontinuado`) | a ficha descontinuada traz a data, lida do histórico; ninguém reativa (P23) |
| B1, B2, B5–B11 | **front** (vitest e e2e) | ver o PR do front |

### 3.2 Refinamento de campos, PR 2 — catálogo de perguntas

| Teste | O que garante |
|---|---|
| `test_catalogo_refinado.py` | destinos da §3.2 (desde a 0042, só as seis do registro ficam na ficha); ~~9 gerais na Intermediária e 22 na Profunda~~; retirada e restrita nunca obrigatórias; `pode_ver`; dispensa por quem e a ordem gestão → natureza → quem → hospedagem; ~~i5 e i8 no crítico da Intermediária~~ (a criticidade não muda o que se pede, P89); componente e dados; Sim/Não e evidência |
| `test_oraculo_do_refinamento.py` | os casos A a F da §10 do README. A, D e F passam; B, C e E ficam `xfail` estrito até a herança do PR 3 |
| `test_conversoes_do_refinamento.py` | o trecho de conversões da 0020: texto → Sim/Não, i5/i12, c2 → o2, o8; idempotente; o valor anterior em `ativo_auditoria` |
| `test_perguntas_restritas_e_retiradas.py` | retirada some e a resposta fica; responder retirada é 422; restrita só para os papéis (403 para os outros, inclusive na evidência); histórico esconde a restrita; Sim/Não com complemento; só seis perguntas aceitam evidência; ~~crítico pede i5 e i8~~ (desde a P89, a criticidade não muda o que se pede) |
| `test_derivados.py` (`test_pergunta_retirada_nao_ganha_nem_perde_derivado`) | o derivado não grava nem apaga em pergunta retirada (a c2 derivada que já existe fica) |
| `test_vocabulario_semeado.py` | a semente bate com `referencias/perguntas.json`, inclusive destino, `restrita_a`, dispensa por quem e texto por natureza |

### 3.3 Refinamento de campos, PR 3 — derivação e herança

| Teste | O que garante |
|---|---|
| `test_derivacao_e_heranca.py` | derivados novos (d2, s2, s3, i6, o2), a criticidade proposta, a triagem 3 derivada no SaaS e o que cada natureza herda |
| `test_oraculo_do_refinamento.py` | os casos A a F da §10 passam todos, com a herança |
| `test_derivacao_e_heranca_na_ficha.py` | pela API: derivados no registro; criticidade proposta e confirmada; módulo lê do pai na hora, sem cópia; herda se vazia (24/11/2026): a resposta do módulo vence a do pai, limpar volta a herdar, pendência só sem resposta nos dois; dados seguem 422; a base conta igual à ficha. Provado por mutação |

### 3.4 Refinamento de campos, PR 4 — registro

| Arquivo | O que prova |
|---|---|
| `test_registro_do_refinamento.py` | o registro só recebe ativo em produção: sem `situacao` entra `em-uso`, e outro valor é 422 (daily de 19/11/2026); produto digital em uma resposta, só na desenvolvida; componente com gestão `ti`, sem área e com os sistemas que o usam ligados; ferramenta só em automação, dados e low-code, ligando à plataforma e trazendo o onde roda dela (e a herança do PR 3 por ela); prévia com os campos da Camada 1 e as perguntas obrigatórias do contexto |
| `test_produto_digital_em_uma_pergunta.py` | a 0021: as três "sim" viram `produto = sim`, com algum "não" viram `nao`, incompletas e já convertidas ficam; as antigas continuam gravadas |
| front `registro.test.tsx` | uma pergunta da natureza por tela, na ordem da regra; o rodapé cobra a da tela; o primeiro passo não pergunta a situação (daily de 19/11/2026); passos e campos que somem no componente, no módulo e em quem tem ferramenta |

### 3.4.1 Ajustes pós-teste, PR A — simulação e registro sobre plataforma

| Arquivo | O que prova |
|---|---|
| `test_simulacao_de_parada.py` | A1: `dentro` sempre derruba, com nível e em cadeia; o filho não derruba o pai |
| `test_o_que_roda_dentro_para_junto.py` | A1 pela API: `/api/impacto/{pai}` lista módulo e extensão com o caminho; descontinuado fica fora; a ficha mostra os dois lados; d3 não muda |
| `test_registro_do_refinamento.py` | A2: low-code e robô sobre plataforma SaaS com a pergunta 3 = "Sim" gravam origem `derivada` e não nascem com divergência; com "Não", a divergência fica |
| front `registro.test.tsx` | A2: plataforma SaaS marca a pergunta 3, com o nome dela no texto; plataforma fora do SaaS não marca |
| front `impacto.test.tsx`, `dependencias.test.tsx` | A1: o caminho "roda dentro de"; a ficha do pai mostra o módulo e o põe em "Se parar, afeta" |

### 3.4.2 Ajustes pós-teste, PR B — ficha e registro

| Arquivo | O que prova |
|---|---|
| `test_oraculo_do_refinamento.py`, `test_ajustes_pos_teste_ficha.py` | B1: ~~o caso F passa com a t1 obrigatória na Intermediária da TO~~; desde a 0042 os casos A a F pedem o do registro, e a t1 saiu (P89) |
| front `respostas.test.tsx` | B2: a herdada aparece aberta na camada, com o valor do pai, o rótulo e o link; pai sem resposta mostra "—" e "(ainda sem resposta)", fora do contador; o editor também |
| `test_ajustes_pos_teste_ficha.py`, `test_registro_do_refinamento.py` | B4: robô com plataforma herda s2 e s4 (domínio e API); sem plataforma, são perguntadas |
| `test_registro_do_refinamento.py`, front `registro.test.tsx` | B5: painel sem plataforma pergunta onde roda logo abaixo dela e grava a hospedagem; com plataforma, não pergunta |
| front `ficha.test.tsx` | B6: nome sem correspondência mostra o texto novo; busca fora diz para tentar de novo; a recusa do Salvar marca o campo trocado, com o foco nele |
| `test_registro_do_refinamento.py`, front `registro.test.tsx` | B7: TO e painel com "Fornecedor (opcional)" no fim da Natureza; o valor fica em `respostas_do_registro.fornecedor` |

### 3.4.3 Ajustes pós-teste, PR C — telas, catálogo e permissões

| Arquivo | O que prova |
|---|---|
| `test_reclassificacao.py`, front `reclassificacoesPendentes.test.tsx` | C1: `pedido_por_mim` na lista; o pedido que a pessoa não decide aparece sem botões, com o aviso certo; "Nenhum pedido aguardando" só com a lista vazia |
| `test_reclassificacao.py` (seção dos pedidos de antes) | migration 0038: o pendente vira `arquivado` sem aplicar, com data, motivo e evento no histórico; rodar de novo não repete; aprovado e recusado ficam; o banco recusa arquivado com quem decidiu; a rota de decisão saiu |
| `test_situacao_de_suporte.py`, `test_ajustes_pos_teste_catalogo.py`, front `tecnologias.test.tsx` | C2: matriz situação de suporte × proposta (só estendido é "evitar"); a 0027 corrige a proposta antiga e não toca na decisão; aviso diferente para proposta e decisão |
| `test_ajustes_pos_teste_catalogo.py`, front `catalogoPage.test.tsx` | C3: versão com marcador de atualização é 422 (domínio e rota); excluir sem ativos (204, inativa, evento), com ativos (409), sem bandeira (403), versão velha (409); a tela pede confirmação e manda a versão |
| `test_ajustes_pos_teste_acessos.py`, front `grupo.test.tsx`, e2e `grupo-do-entra.spec.ts` | C5: login de membro do grupo entra com Leitura (Comum desde a 0039, `test_perfis.py`); convidado de fora sem papel; textos da tela de Acessos |

### 3.4.4 Ajustes pós-teste, PR D — acabamento

| Arquivo | O que prova |
|---|---|
| front `ficha.test.tsx` (acabamento da ficha) | D1 "Responde:" ao lado; D2 uma etiqueta na proposta do registro; D3 ferramenta some quando não se aplica; D4 produto digital só na desenvolvida |
| `test_vocabulario_semeado.py` | D5: o glossário bate com a referência e não tem Q2, Q4… nem colchetes |
| front `registro.test.tsx` | D6: a plataforma lista componentes e produtos primeiro, sem módulos, extensões e painéis |

### 3.6 Varreduras na plataforma, V1 — identificadores técnicos

| Arquivo | O que prova |
|---|---|
| `test_identificadores_tecnicos.py` | domínio sem banco (formato, normalização, `outro` com observação, rótulo curto); oráculo 1 (GUID inválido → 422 com o exemplo), 2 (grupo compartilhado grava e avisa), 3 (sem a bandeira, a ficha não tem a chave), 4 (Responsável → 403 no mapa), 5 (histórico sem o valor); repetido → 409; tipo desconhecido → 422; remover de outro ativo → 404; sem recorte de torre; versão do ativo intacta; o mapa e o CSV com BOM e sem fórmula; `/api/eu` com a bandeira |
| `test_permissoes_por_rota.py` | as quatro rotas novas pedem `mantem_identificadores`; Arquitetura e Plataforma têm a bandeira |

### 3.7 Varreduras na plataforma, V2 — sugestão da varredura

| Arquivo | O que prova |
|---|---|
| `test_regras_da_varredura.py` | domínio sem banco: sugerida, igual, divergência para declarada/derivada/carga, a coleta mais nova vence, descartada não volta, textos; a divergência `varredura` (oráculo 7) com "Usar o valor da varredura", que some quando a ficha concorda; a assinatura (oráculo 8); a hospedagem corrige pelo campo; a dependência `a_confirmar` só em `possiveis` |
| `test_sugestoes_da_varredura.py` | oráculo 6 (resposta `varredura`, completude igual, "Confirmar o que veio da varredura", bloco `a_confirmar`), 7 (nada gravado, divergência, correção grava `declarada`), 8 (manter a ficha não reabre; outro valor reabre), 9 (SSO do Entra só liga depois de confirmado, nem com o provedor registrado depois), 10 (tracejada, fora de d1, em `possiveis`, intocada pelo PUT, confirmada vira `ficha:d1`), 11 (tecnologia descartada → `ja_descartada`), 12 (selo intacto com sugestão e confirmação; corrigir quebra), 13 (hospedagem proposta com fonte e data, 0,5); confirmar todas; versão antiga → 409; não sugestão → 422; lista e início; quem não edita → 403; da revisão: restrita só para quem vê (contagem, confirmar, todos, histórico), sugestão trocada depois da leitura → 409, `Não sei` não é sobrescrito, a `s4` confirmada assume a aresta pendente, hospedagem sugerida não muda o suporte, descarte pela outra ponta, tirar pelo editor é descartar, sugestão em obrigatória aparece em Faltando; conflito da mesma data não alterna, a coleta nova atualiza o fluxo, a sugestão usa as opções que o PUT aceita |
| `test_permissoes_por_rota.py` | confirmação e descarte pedem edição |

### 3.8 Varreduras na plataforma, V3 — uso medido

| Arquivo | O que prova |
|---|---|
| `test_regras_do_uso.py` | domínio sem banco: oráculo 14 (acessos e sem uso → 422), data no futuro, 17 (varredura mais velha não substitui a declarada; a pessoa sempre grava), 16 (antiga só a partir de 180 dias; sem divergência com 150), 15 (em produção sem uso → `uso-situacao` com a correção para substituição); descontinuado com acessos sem correção; assinatura muda com a medição |
| `test_uso_medido.py` | pela API: uso nulo sem medição; gravar é `declarada` com hoje e não mexe na versão nem na completude; 14 → 422; futuro → 422; versão antiga → 409; 15 com a correção aplicada; 16 (150 dias sem divergência, 181 antiga); 17 pela varredura (`igual`, `substituiu`); varredura incoerente recusada; antes → depois na auditoria; filtro `sem_uso_90d`; quem não edita → 403; contagem acima do limite → 422; o sinal `sem_uso_90d` no Início |
| `test_permissoes_por_rota.py` | `PUT /uso` pede edição |

### 3.9 Varreduras na plataforma, V4 — importador

| Arquivo | O que prova |
|---|---|
| `test_regras_do_importador.py` | domínio sem banco: oráculo 18 (e-mail, IPv4, IPv6 e segredo recusados, hora não é IP; contagem acima do limite; GUID, versão e contagem passam; mais de 200 caracteres), a dependência `dados` envia e recebe, `infra` só recebe, `para` e fluxo fora da lista recusados, o JSON do uso, a data AAAA-MM-DD |
| `test_importar_varredura.py` | cabeçalho errado recusa o arquivo; 18 (só a linha cai, a evidência não volta no relatório); 19 (o mesmo arquivo duas vezes: na segunda, só `igual` e a mesma `divergencia_aberta`, e nenhuma escrita; um evento por ativo e rodada); 20 (identificador compartilhado → "informe o código"); identificador de um ativo só resolve; tecnologia fora do catálogo; uso incoerente; motivos de linhas inválidas; simular não grava; um ativo com erro não impede os outros; relatório com uma linha por entrada e sem fórmula; o comando sai com 2 sem arquivo ou com cabeçalho errado; da revisão: o identificador criado pelo arquivo vale na mesma rodada, e a segunda rodada fica "igual" |

### 3.10 Detalhes da varredura (D1)

| Arquivo | O que prova |
|---|---|
| `test_regras_dos_detalhes.py` | domínio sem banco: a linha do conciliador; objeto, ambiente e fonte fora das listas, número negativo ou decimal ou acima do limite, data fora de AAAA-MM-DD, ligação curta, nome vazio; e-mail ou IP no nome ou no detalhe, com ponto antes ou depois (oráculo 5); `²` não é número; textos longos; a decisão da coleta (oráculos 2, 3, 4 e P69); contagens e o texto do evento; dado pessoal e storage lidos do detalhe |
| `test_detalhes_da_varredura.py` | com dados sintéticos na forma do arquivo: cabeçalho e limite de 50 mil linhas; oráculo 1 (simular não grava e prevê `gravado`), 2 (a segunda vez é `igual`, sem evento), 3 (a coleta nova substitui tudo, com evento), 4 (`ignorado_mais_antigo`), 5 (e-mail rejeita só a linha, e não volta no relatório), 6 (ativo inexistente), duas datas rejeitam o ativo, objeto repetido (P68); 7 (resumo do sistema e o campo da ficha), 8 (a plataforma vê as ligações em que é ponta), 9 (schema por acessos, dado pessoal); busca sem acento, página de 100, ambiente sem esconder o job (P71), ordem inválida → 422; CSV com os filtros; 10 (sem detalhes: `null` e `ligacoes: []`); 11 (sem `le_inventario` → 403); 12 (selo e completude intactos); o comando sai com 2 sem arquivo; da revisão: duas datas com objeto repetido rejeitam o ativo, o relatório não repete e-mail nem código inexistente, ativo com todas as linhas rejeitadas sai consolidado, simular não escreve nada, aplicar confirma cada ativo, cabeçalho errado ainda escreve o relatório |
| `test_permissoes_por_rota.py` | as três rotas novas pedem `le_inventario` |

**O arquivo real** (`detalhes_databricks_para_upload_v7.csv`, fora do repositório) foi importado na pilha de e2e, com os 25 códigos cadastrados: simulação com 24 `gravado`, aplicar grava 2.492 objetos, a segunda vez dá 24 `igual`; as 3 linhas rejeitadas são objetos repetidos (P68). O 4MDG tem 1 ligação com catálogo 2, schema 2 e tabela 19, e as 15 de `bronze.4mdg` vêm por acessos. O Databricks tem 24 ligações, não 29 (P72).
### 3.11 Importação da varredura pela tela (U1)

| Arquivo | O que prova |
|---|---|
| `test_importacao_pela_tela.py` | domínio sem banco: o tipo pelo cabeçalho (sugestões, detalhes, desconhecido, sem `;`), vazio e acima do teto, fora de UTF-8 com a frase do Excel, nome sem caminho, só se aplica o mesmo arquivo, uma vez e com simulação de até 24 horas. Pela API: só a Plataforma (Arquitetura, Responsável, Leitura e Gestor de torre → 403); simular não grava e aplicar grava, com contagens por resultado e por alvo; aplicar duas vezes → 409; outro arquivo → 422; simulação vencida → 422; detalhes pelo mesmo caminho; arquivo recusado inteiro; histórico com o nome limpo; relatório CSV sem a evidência; 404 sem importação |
| `test_permissoes_por_rota.py` | as cinco rotas novas pedem `importa_varredura` |
| `test_importacao_em_paralelo.py` | duas aplicações ao mesmo tempo, com transações de verdade: a segunda espera a trava e sai 409; só uma aplicação (sem a trava, o teste falha) |
| `test_importacao_pela_tela.py` (revisão) | falha inesperada não expõe a exceção na resposta nem no relatório; célula gigante é 422 nos dois formatos; o teto do corpo da importação é o dela, não o do Blob |

### 3.12 Funções de negócio escolhidas no Mapa de Capabilities

| Arquivo | O que prova |
|---|---|
| `test_capabilities.py`, `test_camada_1.py` | função fora do mapa é 422 com `Escolha funções de negócio do Mapa de Capabilities.`; o campo da Camada 1 se chama `Funções de negócio (Mapa de Capabilities)` |
| `test_selo.py` | trocar as funções depois de aprovar derruba o selo com `Funções de negócio alteradas` |
| front `capabilities/__tests__/escolherFuncoes.test.tsx` | o modal: marcar e desmarcar caixas (`aria-pressed`), chips com × , Cancelar e Esc descartam, busca sem acento que esmaece o resto e conta, `Mostrar só as escolhidas`, `Salvar sem funções`, o erro deixa o modal aberto, a lista em acordeão em 375px; o campo abre pelo rótulo, pela área vazia e pelo botão |
| front `ficha/__tests__/funcoesDeNegocio.test.tsx` | o modal abre do card lateral, da Identificação e do editor; o lateral grava `PUT /funcoes` com a versão e `funcoes_confirmadas`; quem só lê não vê o botão nem busca o mapa; 409 mantém o modal aberto com a escolha |
| front `registro/__tests__/registro.test.tsx` | o registro escolhe a função no modal e ela vai no `POST /api/ativos` |

### 3.13 Quem usa e para que serve

| Arquivo | O que prova |
|---|---|
| `test_registrar_ativo.py` | o registro ignora `areas` e não cria vínculo em `ativo_area` |
| `test_camada_1.py` | a ficha não tem `Quem usa`: o `PATCH` com `areas` é 422 e o campo `Para que serve (funções de negócio)` continua |
| `test_sem_quem_usa.py` | a API não recebe nem devolve áreas; concluir, reclassificar e corrigir divergência ignoram `areas` mandadas por cliente antigo e guardam os vínculos antigos; o pedido antigo com área que não existe mais é arquivado sem mexer neles |
| `test_funcoes_obrigatorias.py` | funções obrigatórias no registro e na ficha fora do componente; ativo antigo sem função conclui, reclassifica e edita |
| front `registro/__tests__/registro.test.tsx` | a etapa Alcance só com PARA QUE SERVE; sem função escolhida, `Escolha ao menos uma função de negócio no Mapa de Capabilities.` |
| front `e2e/para-que-serve.spec.ts` | em 375px o bloco cabe sem rolagem lateral; sem função o registro não segue; com ela, a ficha mostra `Para que serve (funções de negócio)` e o card `Para que serve`, e não mostra `Quem usa` |
| front `ficha/__tests__/ficha.test.tsx` | o histórico diz `"Quem usa" alterado` |

### 3.14 Daily de 19/11/2026

| Arquivo | O que prova |
|---|---|
| `test_mais_conectados.py` | as conexões contam as duas pontas e separam as "a confirmar"; a ordem por conexões e o limite (12 sem parâmetro, 422 abaixo de 1); o filtro de status; quem não tem dependência não aparece; quem não lê o inventário recebe 403 |
| `test_permissoes_por_rota.py` | `GET /api/dependencias/mais-conectadas` pede `le_inventario`, como `/impacto` |
| `test_uma_base_so.py` | o Início diz "Base: N sistemas ativos" |
| front `app`, `capabilities`, `organizacao`, `tecnologia`, `dependencias` | o menu do MVP; Tech for Tech com duas visões; uma cor só, totais e clique direto na caixa; o status Ativos/Inativos; as caixas por torre; os sistemas mais conectados |

### 3.5 Refinamento de campos, PR 5 — Camada 1, profundidade, completude e selo

| Arquivo | O que prova |
|---|---|
| `test_camada_1_e_selo_do_refinamento.py` | os seis campos e os opcionais; onde roda "a confirmar" como pendência; "Não sei" vale zero e vira "A confirmar"; pergunta 1 = sim é no mínimo Intermediária; criticidade Alta/Crítica sobe a Básica, com histórico, e não desce; o comando com `--simular`; o selo recusa com pendências; preencher o vazio não derruba o selo e mudar derruba; o link de acesso ou suporte; salvar funções e onde roda confirma |
| `test_completude.py`, `test_a_profundidade_pela_triagem.py`, `test_selo.py` | as tabelas antigas com a regra nova; `apoio.deixar_aprovavel` completa a ficha antes de aprovar |

### 3.15 Perfis superusuário, comum e owner (0039)

| Arquivo | O que prova |
|---|---|
| `test_permissoes_por_rota.py` | toda rota na matriz; cada perfil leva 403 exatamente onde falta a bandeira; os perfis semeados e os papéis antigos inativos; cada rota de escrita de um ativo (paisagem, responsáveis, respostas, funções, hospedagem, dependências, tecnologias, desativação, classificação, reclassificação, exceções, identificadores, divergências, uso, varredura, evidência) para superusuário, owner técnico, owner de negócio, owner de outro ativo, comum, responsável sem conta e homônimo; registrar, sugestões de pessoa e `/eu` |
| `test_politica.py` | a regra sem banco: superusuário, owner técnico ou de negócio, owner de outro, sem conta, sem perfil ou desativado; o aprovador do selo |
| `test_perfis.py` | o primeiro superusuário (só sem nenhum ativo, sem caixa, sem voltar depois de removido, recuperação, conta desativada); grupo do Entra vira Comum e externo fica sem; conceder e remover no histórico; ninguém se remove; o último superusuário fica; a 0039 copia o papel e as torres, deixa Comum, roda de novo sem mudar, não mexe em superusuário nem em quem não tem papel, e a aplicação não altera a cópia; a janela do deploy (Comum ativa para o código antigo; o grupo pela função antiga não prende ninguém); a reversão; perguntas restritas só do superusuário; quem registra vira responsável técnico e owner; o histórico da troca de responsável; o relatório |

### 3.16 Inventário de Agentes de IA

Os critérios de aceite do pacote (`inventario-ia/09-plano-e-aceite.md`) são cenários desta
página: um critério sem teste é uma etapa que não está pronta. O texto de cada critério é o do
pacote, menos o do CA-05 e o do CA-19, que a IA-V13 reescreveu; a adaptação ao portal fica nas
colunas da direita. Os caminhos citados no texto são relativos
a `inventario-ia/`. Os testes usam só as fixtures de
`tests/fixtures/inventario_ia/` (data de referência 2026-11-24), nunca os exports reais. Nos
testes, o limite de linhas rejeitadas fica em 25%, porque o arquivo de usuários ativos das
fixtures tem 1 linha inválida em 5.

| # | Critério | Etapa | Onde se prova |
|---|---|---|---|
| CA-01 | Enviar os nove arquivos de `fixtures/` de uma vez cria nove importações; cada uma chega a `concluido` ou a `aguardando_confirmacao` | IA-3 | back |
| CA-02 | O tipo de cada arquivo é reconhecido pelo cabeçalho, mesmo com o arquivo renomeado | IA-2 | back |
| CA-03 | Um CSV com cabeçalho desconhecido termina em `rejeitado`, com mensagem que diz o motivo, e nada é carregado | IA-2 (regra), IA-3 (rota) | back |
| CA-04 | Com o limite de rejeição em 25% (ver nota no fim deste documento), o arquivo de usuários ativos das fixtures pede confirmação, mostrando 2 datas convertidas e 1 linha rejeitada; ao confirmar, importa 4 linhas | IA-2 (regra), IA-3 (rota) | back |
| CA-05 | O original de cada importação, inclusive rejeitada, fica guardado no Blob; a ficha da importação mostra o SHA-256 e os metadados (nome, tamanho, tipo, data de referência, quem enviou e quando). Não há rota que baixe o original (IA-V13) | IA-3 (API), IA-7 (tela) | back e front |
| CA-06 | Durante o processamento de um novo inventário, as telas continuam mostrando o anterior; ao concluir, passam a mostrar o novo | IA-3 | back |
| CA-07 | Se a carga falhar no meio, a importação fica em `falhou`, nenhuma linha dela permanece e a importação ativa anterior continua ativa | IA-3 | back |
| CA-08 | Reenviar um arquivo idêntico a um já concluído pede confirmação | IA-3 | back |
| CA-09 | Reativar uma importação concluída troca a ativa, e as telas refletem a troca | IA-3 | back |
| CA-10 | Só o perfil Administração vê a página Arquivos e consegue chamar os endpoints de importação | IA-3 (rotas), IA-7 (tela) (no portal: bandeira `importa_agentes_ia`, PERFIS §7) | back e front |
| CA-11 | Com as fixtures carregadas e data de referência 2026-11-24, as respostas da API reproduzem os blocos de `fixtures/esperado.json` | IA-4, IA-5 | back |
| CA-12 | Com os exports reais, os indicadores batem com `referencia/valores-de-conferencia.json`: 2.997 registros, 2.563 criados no tenant, 892 com uso, 594 sem dono, 456 usuários ativos, 211.367,6 créditos faturados | conferência manual | fora do CI |
| CA-13 | Com os exports reais, os alertas somam 594, 66, 6, 1.671, 271, 92, 500 e 0, na ordem de `05-regras-de-negocio.md` | conferência manual | fora do CI |
| CA-14 | Clicar em qualquer barra da visão geral abre a lista, a ficha ou o detalhe de consumo indicado em `02-telas-e-comportamento.md`, e o total da lista é igual ao valor da barra. Os pares de filtro e total estão no bloco `cliques` de `fixtures/esperado.json` (47 casos) e de `referencia/valores-de-conferencia.json` (78 casos) | IA-5 (API), IA-8 (tela) | back e front |
| CA-15 | Os filtros da lista se combinam, aparecem na URL e sobrevivem a recarregar a página e a voltar da ficha | IA-9 | front |
| CA-16 | A exportação em CSV traz exatamente os itens do filtro atual, em UTF-8 com BOM e separador ponto e vírgula | IA-5 | back |
| CA-17 | Sem nenhum arquivo carregado, a visão geral e a lista mostram o convite para enviar arquivos, sem erro | IA-4, IA-5 (API), IA-8, IA-9 (tela) | back e front |
| CA-18 | Só com o inventário carregado, a visão geral funciona; os quadros de adoção, consumo e categorias dizem qual arquivo falta | IA-4 (API), IA-8 (tela) | back e front |
| CA-19 | Nenhuma resposta da API, seja JSON, exportação ou qualquer outra, traz o texto das instruções dos agentes, sem exceção (IA-D3, IA-V13) | IA-3 e IA-5 (teste que percorre todas as rotas do módulo, inclusive as de importação) | back |
| CA-20 | Atribuir responsável a um item sem dono remove os alertas "Sem dono" e "Lê SharePoint sem dono" do item e reduz os totais | IA-6 | back |
| CA-21 | Pedir revisão de um item sem responsável é recusado com mensagem que orienta a atribuir um | IA-6 (API), IA-9 (tela) | back e front |
| CA-22 | Marcar para desativação cria o alerta no item; desfazer remove | IA-6 | back |
| CA-23 | Cada ação aparece no histórico da ficha com autor e data | IA-6 | back |
| CA-24 | Depois de importar um novo inventário, responsável atribuído, marcação e histórico continuam no item | IA-6 | back |
| CA-25 | O perfil Leitura não vê os botões de ação, e a API recusa as chamadas | IA-6 (rotas), IA-9 (tela) (no portal: sem a bandeira `governa_agentes_ia`, PERFIS §7) | back e front |
| CA-26 | A aba usa o layout e os componentes do portal; nenhuma dependência nova entrou sem aprovação | IA-7 a IA-9 | front |
| CA-27 | Todas as interações funcionam por teclado, com foco visível | IA-8, IA-9 | front |
| CA-28 | Os logs da importação não contêm e-mails, nomes de pessoas nem conteúdo de linhas | IA-3 | back |
| CA-29 | Os testes que já existiam no portal continuam passando | todas | CI |

### 3.17 Registro de ativo em fluxo único

Os critérios do back do pacote (`registro-unico/05-criterios-de-aceite.md`) são cenários desta
página. O texto é o do pacote, sem cortes; onde o código de hoje é diferente, vale o código, e a
adaptação fica só na coluna da direita, com a pendência. Os critérios do front (CA-231 a CA-246) ficam no repositório
do front.

| # | Critério | Etapa | Onde se prova |
|---|---|---|---|
| CA-201 | `POST /api/ativos` com todos os blocos novos grava o ativo, a paisagem, as respostas e as ligações; ler a ficha em seguida (`GET /api/ativos/{id}`) devolve tudo: N2, criticidade, tolerância, CMDB, link, responsável de negócio, respostas e ligações | RU-2 | back, com banco |
| CA-202 | **Atomicidade.** Em cada caso de falha (N2 de outra torre, criticidade fora do dicionário, URL com credencial, pergunta dispensada, pergunta restrita, valor fora das opções, ligação externa sem sentido, ligação com ativo inexistente), a resposta é 4xx e o banco fica **igual**: nenhum ativo, pessoa, resposta, dependência nem evento a mais (contagem de linhas antes e depois, em todas as tabelas tocadas) | RU-2 | back, com banco (ativo inexistente é 422, não 404: RU-P4) |
| CA-203 | **Compatibilidade.** O corpo de hoje, sem os blocos novos, produz o mesmo resultado de hoje, e os testes de registro que já existem passam **sem edição** | RU-2 | back, com banco |
| CA-204 | **Uma regra, uma frase.** Para o mesmo erro, o registro completo devolve o **mesmo** código e a **mesma** mensagem que o caso de uso individual (`editar_paisagem`, `responder`, `salvar`). Teste parametrizado que compara os dois | RU-2 | back, com banco |
| CA-205 | A natureza segue calculada pelo servidor: corpo com campo de natureza é recusado com a frase de hoje; a natureza gravada é a do funil | RU-2 | back, com banco (hoje o campo é ignorado, não recusado: P82 e RU-P3) |
| CA-206 | **Origens.** Resposta que a pessoa deu é gravada com origem `declarada` e a pessoa como autora; a triagem leva as origens de `origens_da_triagem`; criticidade informada não é sobrescrita por `reaplicar_derivados`; pergunta que não veio no corpo **não** vira resposta (a não ser derivado marcado com a origem) | RU-2 | back, com banco |
| CA-207 | **Permissões** (matriz de `PERFIS-E-PERMISSOES.md`): quem registra hoje registra completo; quem não pode registrar recebe 403; fora do escopo de torre, como hoje; responsável de negócio novo por perfil sem direito recebe 403 "escolha uma pessoa da lista". Há teste para quem pode, quem não pode e quem está fora do escopo (regra do `CLAUDE.md`) | RU-2 | back, com banco |
| CA-208 | Pergunta restrita no corpo, para perfil sem direito: 403 e **nada** gravado | RU-2 | back, com banco |
| CA-209 | **Selo e histórico.** O ativo nasce "Nunca aprovado"; não há evento de quebra de selo; existe o evento `registrado`. Os eventos de paisagem e de resposta que o registro completo acrescentar estão **listados e justificados** na pendência D-20 | RU-2 | back, com banco (o pacote supunha eventos por bloco; o que entra no histórico está na RU-P5, que corrige a D-20) |
| CA-210 | **Convivência de ligações.** A resposta `s4 = SSO pelo Microsoft Entra ID` e as ligações de dados enviadas no mesmo corpo coexistem; nenhuma apaga a outra, em qualquer ordem das respostas | RU-2 | back, com banco |
| CA-211 | **Regras puras sem banco.** Toda regra nova de `dominio/` (conjunto de perguntas repetidas, `sem_dados` com ligações, montagem de origem e destino a partir do sentido, teto de linhas) tem teste unitário sem banco | RU-1 | back |
| CA-212 | **Camadas.** `tests/test_as_camadas_sao_respeitadas.py` verde; rota sem regra de negócio; caso de uso sem SQL fora de `banco/`; `dominio` não importa ninguém | RU-1, RU-2 | back |
| CA-213 | **Sem mudança de banco.** Nenhum arquivo em `app/banco/migrations/` novo ou alterado; `test_schema_bate_com_migration` verde | RU-1, RU-2 | back |
| CA-214 | **Contrato.** O OpenAPI (`/api/openapi.json`) mostra os campos novos com descrição em português e os nomes do `03-contrato-da-api.md`; `test_nomes_do_openapi` verde; o arquivo `saida-do-back\openapi.json` existe | RU-2 | back (o arquivo exportado fica na pasta do pacote, fora do repositório) |
| CA-215 | **As pré-checagens não mudam.** `POST /api/registro/identificacao`, `/funil` e `/profundidade` têm contrato e testes iguais aos de hoje | RU-2 | back |
| CA-216 | **Documentação e gates.** `API.md`, `REGRAS-DE-NEGOCIO.md` (a seção do registro diz "um passo só"), `PLANO-DE-ENTREGA.md`, `PLANO-DE-TESTES.md` (seção nova com estes critérios), `PENDENCIAS.md` e `docs/historico.md` atualizados; `ruff check .`, `python -m pytest` e `quality-gates --base origin/main` verdes | todas | back |

### 3.18 O ativo tem só o que o modal de registro pergunta (P89)

Decisão do dono do produto de 11/12/2026. Substitui B2, D3, o "Crítico na Intermediária", as
de dependência opcionais na Básica, o prazo de 6 meses da Profunda e os números da prévia do
registro que o CA-215 congelava (a prévia continua no contrato, com as contagens iguais e o
prazo de 12 meses, até a rodada 2).

| Critério | O que prova | Onde |
|---|---|---|
| CA-1 | Toda pergunta com destino `ficha` está em `PERGUNTAS_DO_REGISTRO` ou na lista de exceções aprovada (vazia); a lista só tem perguntas da ficha; nenhuma fica restrita | `test_ativo_so_o_registro.py`, `test_perguntas_aplicaveis.py` |
| CA-2 | O `POST /api/ativos` com as respostas do modal não deixa pergunta pendente em nenhuma profundidade nem criticidade; sem o2, i10 ou s4, a pendência aparece; na Básica a ficha pede o mesmo | `test_ativo_so_o_registro.py`, `test_camada_1.py` |
| CA-3 | Tecnologias de base fora da completude por padrão (`na`, sem pendência); o selo vale 12 meses em qualquer profundidade; a prévia diz 12 | `test_ativo_so_o_registro.py`, `test_tecnologias_na_completude.py`, `test_selo.py`, `test_registrar_ativo.py` |
| CA-4 | A criticidade e a profundidade não mudam o que se pede (sem "Crítico na Intermediária"); as dispensas continuam; os casos A a F pedem o do registro | `test_ativo_so_o_registro.py`, `test_catalogo_refinado.py`, `test_oraculo_do_refinamento.py`, `test_perguntas_restritas_e_retiradas.py` |
| CA-5 | O Impacto ignora a infraestrutura declarada na ficha (d2) e as funções afetadas da d3; conta a ferramenta do registro e a infraestrutura da varredura confirmada, que guarda a fonte | `test_ativo_so_o_registro.py`, `test_manter_dependencias.py` |

Os testes de mecanismo (responder, evidência, restrição, derivado, varredura) usam a fixture
`catalogo_antes_da_0042` (`tests/conftest.py`), que devolve à ficha, só na transação do teste,
as perguntas que eles usavam; a obrigatoriedade não volta.

### 3.19 PUT das dependências só com os dados (RF-2)

| Critério | O que prova | Onde |
|---|---|---|
| CA-247 | Ativo com infraestrutura, "para junto", funções afetadas e as duas marcas: `substituir` = `dados` troca as ligações de dados e `sem_dados` e não perde nada do resto (banco comparado antes e depois); campo do resto no corpo, ou ligação `infra` ou `para`, é 422 e não grava | `test_manter_dependencias.py` |
| CA-248 | Sem `substituir`, ou com `tudo`, substitui tudo como antes; os testes de dependências e do registro único passam sem alteração | `test_manter_dependencias.py`, `test_registro_unico.py` |
| CA-249 | Regra sem banco: `dados` recusa infra, para, funções e as marcas; `tudo` aceita; outro valor é recusado, também pela rota | `test_manter_dependencias.py` (`tipos_substituidos`) |
| CA-250 | Com `substituir` = `dados`: superusuário e responsável técnico gravam; quem só lê e quem está fora do escopo recebem 403; versão velha é 409 e não grava | `test_manter_dependencias.py` |

### 3.20 "Não sei" nos campos e todas as faltas do registro (FN-1)

| Critério | O que prova | Onde |
|---|---|---|
| CA-300 | A `RegraViolada` com campo sai `{detalhe, campo}`; com mais de uma falta, também `faltas[]`; sem campo, o corpo de antes | `test_erros_com_campo.py` |
| CA-301 | Os erros de pessoa (pessoa não cadastrada, e-mail inválido do responsável digitado, D20-rev) dizem `responsavel_tecnico` ou `responsavel_negocio` | `test_responsavel_informado.py` |
| CA-302 | O registro devolve todas as faltas, na ordem do modal, e a marca tira o campo da lista | `test_nao_sei_nos_campos.py`, `test_faltas_do_registro.py` |
| CA-303 | Todo código da lista aceita "Não sei"; valor e marca juntos, código desconhecido ou repetido são 422 com o campo; a marca grava na ordem da lista e a ficha mostra `nao_sei` | `test_nao_sei_nos_campos.py`, `test_faltas_do_registro.py` |
| CA-304 | Nome, descrição, status, produto e Owner recusam "Não sei" (D6) | `test_nao_sei_nos_campos.py`, `test_faltas_do_registro.py` |
| CA-305 | Gestão `ns` registra o ativo na fila; sem gestão é 422 `modelo_gestao`; "não sei" na triagem conta como "não" | `test_nao_sei_nos_campos.py`, `test_registrar_ativo.py` |
| CA-306 | A torre em "Não sei" dispensa líder e N2 e conta uma pendência | `test_completude.py`, `test_faltas_do_registro.py` |
| CA-307 | O técnico é obrigatório, ou "Não sei" | `test_nao_sei_nos_campos.py`, `test_registrar_ativo.py` |
| CA-308 | A completude dá peso 0 ao `nao_sei`; as pendências dizem "Não sei: …", no campo e na pergunta; o selo conta o mesmo número; responder tira a marca | `test_completude.py`, `test_faltas_do_registro.py` |
| CA-309 | `ativo.campos_nao_sei` bate com o ORM e o banco recusa código de fora e repetido | `test_schema_bate_com_migration.py`, `test_faltas_do_registro.py` |
| CA-310 | `POST /api/registro/faltas` devolve o que o envio recusaria, sem gravar; permissão igual à do registro | `test_faltas_do_registro.py`, `test_permissoes_por_rota.py` |
| CA-311 | `/identificacao`, `/funil` e `/profundidade` passam sem edição | os testes delas |

### 3.21 Termos e pessoas com vários nomes (FN-2)

| Critério | O que prova | Onde |
|---|---|---|
| CA-333 | A 0054 troca os rótulos de `azure`, `onprem` e `confirmar` (onde roda) e de `confirmar` (status); os códigos ficam, nenhuma linha de `ativo` ou `ativo_hospedagem` muda, e rodar duas vezes dá o mesmo | `test_rotulos_de_onde_roda.py` |
| CA-334 | A completude, a quebra do selo, o bloqueio ("Bloqueado: N pendências") e as mensagens usam os rótulos do CONTEXT; o canal e o link deixam de usar o mesmo rótulo; "a confirmar" não aparece no Início, na fila, no catálogo nem no histórico do registro | `test_termos_do_html.py` |
| CA-335 | `parece_varias_pessoas`: vírgula, ponto e vírgula, barra ou " e " entre nomes dão verdadeiro; nome simples, falso | `test_nome_de_pessoa.py` |
| CA-336 | As sugestões de pessoa e a ficha trazem o aviso; a pessoa não é apagada, separada nem ganha e-mail | `test_aviso_de_varias_pessoas.py` |
| CA-337 | `relatorio_de_pessoas` lista sem e-mail e vários nomes, com os ativos e os campos, numa transação só de leitura | `test_relatorio_de_pessoas.py` |
| CA-338 | O CONTEXT.md tem os termos da §5 do plano FN e a D12 | revisão do PR |
| CA-339 | A ficha traz `campos_nao_sei` e, em cada pendência, o `campo` da API que a tela abre (a chave da Camada 1 com outro nome vira `descricao`, `cmdb_codigo`, `acesso_suporte_url` ou `tecnologias_texto`; a pergunta leva o próprio id) | `test_ficha_com_campo_e_nao_sei.py` |
| CA-340 | `PUT /api/ativos/{id}/registro` grava os passos numa transação e numa versão, devolve a ficha com a versão seguinte, e o fornecedor é editável (P102) | `test_editar_registro.py` |
| CA-341 | Versão desatualizada é 409 com a frase de `edicao_de_ativo`, e nada é gravado | `test_editar_registro.py` |
| CA-342 | Recusa em qualquer bloco desfaz tudo; marcar "Não sei" tira o campo das faltas do registro, e a ficha o mostra como pendência "Não sei" | `test_editar_registro.py` |
| CA-343 | Nome, régua, gestão, produto, triagem e `desativado` são 422 com a frase que diz o caminho (D3, D4, D11) | `test_editar_registro.py` |
| CA-344 | Permissão: o Owner do ativo e o superusuário editam; Owner de outro ativo e comum levam 403, na edição e na pré-checagem; só o superusuário troca o Owner | `test_editar_registro.py`, `test_permissoes_por_rota.py` |
| CA-345 | Uma edição é uma versão, um autor e uma linha da trilha por coluna; o selo quebra com os motivos, sem repetir | `test_editar_registro.py` |
| CA-346 | O "Não sei" substitui o valor e o antigo fica na trilha (Q3); responder tira a marca; valor e marca juntos é 422 com o campo; fornecedor e empresa terceira em "Não sei" saem | `test_editar_registro.py` |
| CA-347 | A pré-checagem em edição (`POST /api/ativos/{id}/registro/faltas`) não grava e usa a mesma conferência de marcas | `test_editar_registro.py` |
| CA-380 | A planilha baixada e subida sem mudança não altera nenhum ativo: tudo `sem_mudanca`, sem nova versão nem histórico | `test_planilha_de_ativos.py` |
| CA-381 | Editar uma célula muda só aquele campo; o histórico diz quem mudou; célula vazia mantém o valor e "Não sei" marca o campo | `test_planilha_de_ativos.py` |
| CA-382 | Linha nova cria o ativo com pendências e classificação "a confirmar"; sem Nome e O que faz é recusada com o que falta; torre e Owner ficam pendentes | `test_planilha_de_ativos.py` |
| CA-383 | Linha de versão antiga ou com valor inválido é recusada sozinha, as outras seguem, e o relatório diz o motivo; a aplicação só roda o que a simulação aprovou (ativo que mudou depois é recusado) | `test_planilha_de_ativos.py`, `test_planilha_de_ativos_dominio.py` |
| CA-384 | Só o superusuário sobe a planilha; os outros levam 403; baixar é de quem lê o inventário | `test_planilha_de_ativos.py`, `test_permissoes_por_rota.py` |
| CA-404 | A planilha baixada só tem colunas de campos do modal de registro (perguntas o2 com a empresa terceira, s4, o3, i8 e i10), mesmo com pergunta ativa fora do modal no catálogo; i10 "Sim" sem link grava | `test_planilha_de_ativos.py`, `test_planilha_de_ativos_dominio.py` |
| CA-405 | Sem a coluna Camada, a linha nova exige só Nome e O que faz e cria o ativo na fila de classificação | `test_planilha_de_ativos.py`, `test_planilha_de_ativos_dominio.py` |
| CA-406 | Planilha antiga com colunas que saíram (Camada, pergunta fora do modal) é aceita; as colunas são ignoradas e o `aviso` da linha as cita | `test_planilha_de_ativos.py`, `test_planilha_de_ativos_dominio.py` |
| CA-439 | `PUT /api/ativos/{id}/registro` com obrigatórias já em branco grava o que mudou (200, versão seguinte) e o que falta fica como pendência da ficha; deixar sem resposta um obrigatório respondido segue 422 com o `campo`; a pré-checagem segue com todas as faltas no mesmo formato; valor inválido segue 422, versão desatualizada 409, Owner de outro ativo e comum 403 | `test_editar_registro.py` |
| CA-441 | `POST /api/ativos` com as mesmas faltas segue recusado (422 com todas as faltas) | `test_editar_registro.py` |
| CA-442 | na edição, a régua, a gestão, o produto e a triagem são editáveis e recalculam a classificação; mandar o gravado não muda nada; régua incompleta, fornecedor dentro da régua e gestão fora da lista são 422 com o campo; os derivados seguem 422; mudar a classificação quebra o selo; superusuário e Owner do ativo editam, Owner de outro ativo e comum 403 | `test_escolher_a_natureza.py`, `test_editar_registro.py` |
| CA-443 | tipo das respostas diferente do informado (declarado no registro novo, o da ficha na edição): as pré-checagens mostram `natureza_a_escolher`; o envio sem `natureza_que_vale` é 422 com os dois tipos e nada grava; `respostas` aplica a classificação das respostas; `informado` mantém o tipo (edição) ou vale o declarado com derivados coerentes (registro novo), e o que ele pede e as respostas não dão é 422 no campo `natureza_que_vale`; sem divergência a escolha é ignorada | `test_escolher_a_natureza.py`, `test_a_natureza_informada.py` |
| CA-444 | o histórico guarda o evento `natureza_escolhida` com os dois tipos, a escolha, quem e quando; as respostas ficam como vieram | `test_escolher_a_natureza.py` |
| CA-445 | o ativo na fila sai dela quando a edição grava tipo e gestão (classificação concluída); o sem tipo ganha o das respostas sem pergunta | `test_escolher_a_natureza.py` |
| CA-446 | reclassificar e concluir aceitam só `natureza` (e `principal_id` para módulo e extensão) e gravam; a régua, a triagem, a profundidade e a resposta de produto ficam; o principal sem `principal_id` é o que o ativo já tem; o subtipo e o "parte de" não são adivinhados; natureza fora da lista, principal que falta, sobra ou não existe, gestão que falta e a forma misturada são 422 com o campo e nada grava; o selo quebra e o histórico conta como antes; a fila segue 409; a forma pela régua continua valendo | `test_reclassificar_so_a_natureza.py`, `test_reclassificacao.py` |
| CA-446 (campo) | na edição do registro, o tipo declarado diferente da natureza atual muda a classificação: igual à atual não muda nem pergunta; com a régua gravada dando outra, pergunta (pré-checagem e 422) e `informado`/`respostas` gravam e vão ao histórico; com a régua enviada dando a mesma, vale sem pergunta; sem régua, vale direto e o ativo sai da fila com gestão (ou segue nela sem); a triagem não é exigida; módulo ou extensão sem principal é falta em `respostas_do_registro`; o principal vem da régua enviada ou do que o ativo tem; o selo quebra; a planilha só grava o campo; superusuário e Owner do ativo podem, Owner de outro e comum levam 403 | `test_natureza_do_campo_vale.py` |
| CA-447 | nenhum dos dois pede a triagem: o ativo sem triagem reclassifica e nenhuma triagem nova é gravada; as correções de divergência são um clique: `triagem` muda só a resposta apontada (as outras três ficam), `gestao` muda a gestão sem gravar triagem, a natureza fica, o histórico e o selo seguem a mudança de classificação, e nenhuma opção é do tipo `reclassificacao` | `test_reclassificar_so_a_natureza.py`, `test_reclassificacao.py`, `test_divergencias.py` |
| CA-448 | permissões sem mudança: superusuário e Owner do ativo reclassificam e concluem; Owner de outro ativo e comum levam 403 | `test_reclassificar_so_a_natureza.py` |
| CA-456 | varreduras brutas, casamento: identificador técnico igual (sem diferença de grafia) casa na hora; chaves da linha que levam a ativos diferentes contam como compartilhado; identificador de vários ativos não casa e conta como compartilhado; sem identificador, o nome de sistema parecido (trigramas, fora os desativados) gera só uma sugestão de identificador no ativo mais parecido, sem gravar dado da linha; empate e nenhum parecido são só contagem; a sugestão que já é identificador de outro ativo casa por ele; tipo Outro e formato errado são recusados; o mesmo nome consulta o banco uma vez por importação; a coleta mais nova atualiza a sugestão | `test_regras_do_casamento.py`, `test_casamento_com_ativos.py` |
| CA-457 | sugestão de identificador na ficha: superusuário e Owner do ativo a veem, confirmam (vira identificador; histórico "Identificador técnico adicionado (Entra ID)", sem o valor) e descartam (não volta na importação seguinte); Comum, Owner de outro ativo e quem só tem `importa_varredura` não recebem a chave e levam 403; sem sessão 401; `ref` de outro ativo 422; versão antiga 409; "confirmar todas" não a inclui | `test_casamento_com_ativos.py` |
| CA-458 | usado nos últimos 90 dias: sim se qualquer fonte mostra atividade; não só quando todas as fontes que cobrem o ativo (identificador da plataforma) têm coleta sem atividade; sem fonte que cubra, ou com uma que cobre sem coleta, sem informação; a coleta mais nova da mesma fonte substitui a anterior (que fica na trilha) e a mais velha não muda nada; a medição declarada mais nova que a coleta não muda; a combinação regrava o uso com origem `varredura` | `test_regras_do_casamento.py`, `test_casamento_com_ativos.py` |
| CA-449 | arquivo acima de 10 MB sobe em partes de até 8 MiB, com andamento por arquivo; parte acima de 8 MiB é 413; a rota da parte tem teto próprio no middleware | `test_ca449_*` (`test_importacao_bruta.py`, `test_arquivo_bruto.py`) |
| CA-450 | envio interrompido continua da primeira parte que falta (`GET`); parte repetida com o mesmo hash não muda nada; fora de ordem ou com outro conteúdo é 409 com a parte esperada; arquivo que mudou falha; envio parado há 24 h falha | `test_ca450_*` |
| CA-451 | leitura em fluxo: a linha cortada entre partes (em aspas, no meio de um caractere UTF-8) é lida uma vez, em cortes em todos os pontos de uma amostra; defeito do conteúdo fecha a importação com o motivo | `test_ca451_*` |
| CA-452 | o arquivo é reconhecido pelo cabeçalho (os três formatos); sem uso é "não usado" e não se envia; desconhecido e o Illumio regravado pelo Excel são recusados com a frase | `test_ca452_*` |
| CA-453 | o relatório traz por arquivo linhas, casadas, por nome parecido, sem correspondência e rejeitadas; nenhum valor da linha sem par (nem e-mail) no relatório, no resumo ou no banco; só o casado fica na área do resultado e se apaga ao aplicar | `test_ca453_*` |
| CA-454 | o mesmo arquivo duas vezes no envio é avisado ("repetido de") e lido uma vez; o já aplicado é avisado | `test_ca454_*` |
| CA-455 | permissão: com `importa_varredura` cria, envia, consulta e aplica; comum 403; sem sessão 401; parte de importação de outra pessoa 403 | `test_ca455_*`, `test_permissoes_por_rota.py` |
| CA-459 | Databricks: cada ativo casado recebe nos detalhes o schema, as tabelas, os jobs e os pipelines com `sentido` (linhagem: origem lê, destino escreve; ação por lista fechada, a outra conta sem sentido), acessos, pessoas e aplicativos distintos, execuções, última execução e resultado; a pessoa é só contagem; nenhum e-mail, dono, autor, comentário, tag nem caminho de storage no banco, no resumo ou no relatório; o filtro `?sentido=` (outro valor 422) e a coluna do CSV; com a plataforma da varredura marcada na ficha, ela é a outra ponta e cada ativo ganha a ligação `dados` a confirmar com ela no sentido dos detalhes, também quando a marca vem depois (P145); sem a marca, ou com duas, o resumo conta e nada é sugerido | `test_leitor_databricks.py`, `test_coleta_databricks.py`, `test_detalhes_com_sentido.py`, `test_ligacao_com_a_plataforma.py`, `test_regras_dos_detalhes.py` |
| CA-460 | a linhagem entre schemas de dois ativos vira uma dependência `dados` a confirmar por par (fonte `varredura:databricks`, data da coleta, evidência "N tabelas, M eventos em 90 dias"); a descartada não volta; o fluxo dentro do mesmo ativo e a ponta sem ativo não ligam nada | `test_leitor_databricks.py`, `test_coleta_databricks.py` |
| CA-461 | o uso em 90 dias da fonte `databricks` em cada ativo coberto (sim com atividade, não sem), combinado pela regra do CA-458 e na ficha | `test_coleta_databricks.py` |
| CA-462 | a coleta nova substitui os detalhes de (ativo, databricks) inteiros, a mais velha não muda nada; o CSV do conciliador segue aceito sem `sentido`. E2E da tela: no par do front | `test_coleta_databricks.py`, `test_detalhes_com_sentido.py` |
| CA-463 | recurso da Azure casado (tag, depois grupo) entra nos detalhes da Azure (nome, tipo, grupo, região, ambiente) e sugere "Nuvem Aegea (Azure)" com a lista por tipo; o mesmo recurso em dois arquivos é um só; onde roda declarado diverge; nada de host, FQDN, IP, endpoint, computador ou dono na área, no banco ou na ficha; `fonte=azure` nas rotas de detalhes e no CSV | `test_leitores_azure_entra.py`, `test_aplicar_varredura_azure_entra.py` |
| CA-464 | ligação entre dois ativos casados (App Insights, Data Factory, Logic Apps, mensageria) vira uma ligação de dados a confirmar `varredura:azure` por par, com evidência; ponta sem ativo só conta; nome de recurso de dois ativos é compartilhado; o arquivo de ligação antes do de recursos é 409; a descartada não volta | `test_leitores_azure_entra.py`, `test_aplicar_varredura_azure_entra.py` |
| CA-465 | login por ativo: sucesso e falha em 30 dias pelo nome do aplicativo (casado pelo `appId` na mesma importação), último login pelo `appId`, data da coleta; pessoas distintas nulo; a coleta mais nova substitui, a velha não muda, a troca vai à trilha | `test_leitores_azure_entra.py`, `test_aplicar_varredura_azure_entra.py` |
| CA-466 | uso em 90 dias: Entra sim por sucesso ou último login recente, não só pelo último login de mais de 90 dias; 30 dias sem sucesso não dizem não; Azure só sim pelas chamadas, nas duas pontas | `test_leitores_azure_entra.py`, `test_aplicar_varredura_azure_entra.py` |
| CA-467 | varreduras brutas, Illumio: o par de aplicações casadas pelo `illumio_rotulo_app` vira ligação `dados` a confirmar, origem → destino, uma por par de ativos, fonte `varredura:illumio` e data da coleta, com porta, protocolo, fluxos, volume e primeira/última detecção na evidência; a mesma coleta de novo é `igual` e a descartada não volta; ponta sem aplicação, sem ativo ou a mesma aplicação não liga; nenhum IP, host, usuário, processo ou FQDN no banco, na área do resultado, no resumo, no relatório ou no histórico | `test_leitor_do_illumio.py`, `test_trafego_do_illumio.py` |
| CA-468 | dois TrafficData idênticos na mesma importação: o segundo é "repetido de" o primeiro, não é enviado e não conta de novo (nem linhas, nem fluxos) | `test_trafego_do_illumio.py` |
| CA-469 | uso em 90 dias da fonte Illumio em cada ponta casada: sim com a maior detecção até 90 dias antes da coleta (ou depois dela), não se mais velha e toda linha traz a última detecção, nada sem data; data depois de amanhã não se reconhece; acessos com teto do `bigint`; combinado pela regra do CA-458 | `test_leitor_do_illumio.py`, `test_trafego_do_illumio.py` |
| CA-471 | período do login do Entra por extenso ("últimos 30 dias") é lido como 30 e a linha entra; mais de um número ou fora de 1 a 90 dias segue recusado | `test_recusas_da_pasta_real.py` |
| CA-472 | nome de tabela com acento é lido no `dbx_tabelas`, no `dbx_uso_tabelas_90d` e no `dbx_linhagem_tabelas_90d`; com símbolo (`{}`, `+`, `=`, `:`) ou espaço segue recusado | `test_recusas_da_pasta_real.py` |
| CA-473 | "12.0" nas execuções do `dbx_jobs` vale 12; "12.5" segue recusado | `test_recusas_da_pasta_real.py` |
| CA-474 | grupo de recursos da Azure com ponto é lido; com cara de domínio ou IP segue recusado, sem repetir o valor | `test_recusas_da_pasta_real.py` |
| CA-475 | linhagem só com arquivo no storage, pipeline chamando pipeline sem destino (com `sentido` vazio ou aceito, como o "chama pipeline" da coleta real), recurso auxiliar da Azure com ponto no nome, dependência com destino só IP e login sem nome do aplicativo contam como ignorada, com o motivo, e não somam em rejeitadas; o resumo traz `ignoradas`, `ignoradas_por_motivo` e `linhas_ignoradas`, e o relatório CSV a coluna `ignoradas` | `test_recusas_da_pasta_real.py`, `test_importacao_bruta.py` |
| CA-476 | a pasta inteira escolhida na tela sobe sem parar por ordem de envio (os arquivos de recurso da Azure e o `entra_service_principals` primeiro) | front (`useImportacaoBruta`); o back mantém o 409 de `depois_de` |

## 4. Critério de pronto

Uma etapa está pronta quando:

1. todos os cenários da tabela que caem nela têm teste, e passam;
2. `ruff check .` está limpo;
3. o CI está verde, com a matriz de migrations em Postgres 15, 16 e 17, com e
   sem superusuário;
4. a revisão do Codex (`PROMPT-REVISAO-CODEX.md`) não deixou achado de
   severidade alta aberto.
