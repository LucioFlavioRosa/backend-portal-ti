# Pendências

O que a especificação **não decide**. A regra para cada item: implementar o
comportamento indicado como **provisório** atrás de um ponto único (função ou
dicionário), com teste que leva o nome da decisão, para que a mudança toque um
lugar só. Quem decide está na última coluna. Item novo entra aqui no mesmo PR
que o encontrou.

## Decisões de negócio

| # | Pendência | Provisório (o que o protótipo faz) | Quem decide |
|---|---|---|---|
| P1 | **"Não sei" na triagem conta como "não".** Pode subestimar a profundidade de um ativo arriscado | conta como "não" (`profundidade.contar_sim`) | Aegea (TI + Segurança) |
| P2 | **Base da fila de classificação.** A fila conta todos os ativos não desativados; os outros números contam a base em uso. Os números do Início não são da mesma base | fila sem o filtro de situação, igual ao protótipo; o Início mostra a nota "inclui implantação e a confirmar" | Peers + Aegea |
| P3 | **Dados e analytics fora de SaaS informam tecnologias de base?** (`COMP_CFG.dados = true`) | sim, informam | Arquitetura |
| P4 | **Produto digital exige as três respostas "sim"** (PO, backlog, métrica) | exige as três | Aegea (área digital) |
| P5 | **Os 3 ativos que "pela régua não deveriam ser ficha"** (benefício, fonte pública, integração) | carregar e deixar na fila com o motivo | Peers |
| P6 | **Leitura restrita por torre?** | leitura aberta a todo papel do portal; escrita restrita por escopo | Aegea (Segurança) |
| P7 | **Quem aprova o selo quando o aprovador não tem conta no portal** (responsável sem `usuario` ligado) | só `aprova_selo_de_qualquer_ficha`; a ficha mostra "aprovador sem acesso ao portal" | Aegea |
| P8 | **Radar `proibido` em ativo existente**: só sinaliza ou também bloqueia a aprovação do selo? | só sinaliza (risco tecnológico); bloqueio só em ativo novo | Arquitetura |
| P9 | **A tolerância à parada da carga em texto livre** que não converte em horas | fica em falta, com o texto no histórico | Peers |
| P11 | **Prazo máximo da exceção.** O front antigo fala em 24 meses; as regras não | sem prazo máximo | Arquitetura |
| P12 | **Quebra do selo quando quem corrige não é o aprovador.** Só o back antigo do front fazia isso | toda edição quebra o selo (§12 das regras) | Aegea |
| P13 | **Decidido (06/11/2026):** extensão feita pela Aegea informa tecnologias de base, como dizem as regras; o protótipo dispensava (`completude._tecnologias_nao_se_aplicam`) | decidido | Lucio | **Substituída no PR 5 do refinamento de campos:** extensão não informa tecnologias de base (vêm do principal).
| P14 | **Decidido (06/11/2026):** a torre é opcional no registro, dentro do escopo de quem registra (`politica.exigir_torre_ao_registrar`) | decidido | Lucio |
| P15 | **Substituída pela P23 (16/11/2026).** Era: reativar um ativo descontinuado pede o mesmo que desativar | substituída | Lucio |
| P16 | **Resolvido (07/11/2026):** o provedor casa pelo código sem hífen nem pontuação (`dominio/dependencias.codigo_compacto`): "Microsoft Entra ID" (`microsoft-entra-id`) casa com o mapa `microsoft-entraid`. Quem respondeu antes de o provedor existir ganha a ligação quando ele é registrado (T8) | resolvido | — |
| P17 | **Decidido (06/11/2026):** só o radar decidido pela Arquitetura barra ativo novo, e a proposta `proibido` não barra; a exceção pode ser aceita antes de a tecnologia estar ligada; `n_ativos` não conta ativo desativado, mas o detalhe da tecnologia lista todos | decidido | Lucio |
| P18 | **Correção que muda a classificação.** Responder o outro valor na triagem e mudar a gestão viram pedido de reclassificação, com a justificativa gerada. O pedido guarda a divergência. **Atualizado (16/11/2026, README de refinamento de campos, B3):** enquanto o pedido está pendente, a divergência continua aberta, "aguardando a Arquitetura", e contando; só o pedido aprovado a resolve | decidido | Peers |
| P19 | **Decidido (08/11/2026):** onde roda se pergunta no registro e nasce confirmado. A pergunta não aparece para quem roda dentro de outro sistema (herda dele, seja qual for a natureza); vem marcada com a pista do registro (SaaS para fornecedor com gestão do fornecedor; unidades operacionais para quem conversa com equipamentos); "Não sei" deixa a proposta sem confirmar. A nuvem própria da Aegea é sempre Azure | decidido | dono do produto |
| P20 | **Decidido (08/11/2026):** ao concluir a classificação ou aprovar a reclassificação para dentro de um sistema principal, onde roda segue o do principal, a menos que já tenha sido confirmado (`classificar_ativo._herdar_onde_roda`) | decidido | dono do produto |
| P21 | **Decidido (08/11/2026):** sistema desativado não pode ser escolhido como principal (`registrar_ativo.calcular_classificacao`) | decidido | dono do produto |
| P22 | **Decidido (08/11/2026):** a parte de uma solução da Aegea (`parte_de`) perde o selo quando o principal muda, como módulo e extensão (`edicao_de_ativo.quebrar_selo_dos_dependentes`) | decidido | dono do produto |
| P23 | **Decidido (16/11/2026), no PR 1 do refinamento de campos:** descontinuar é definitivo. Ninguém reativa um ativo descontinuado: `PATCH .../paisagem` com outra situação é 422 (`editar_paisagem.ATIVO_DESCONTINUADO_NAO_VOLTA`), e a ficha fica somente leitura, com "Descontinuado em dd/mm/aaaa". Se o ativo voltar a ser usado, registra-se um novo. **Cancela o botão "Reativar" do PR 8 do README** | decidido | dono do produto |
| P24 | **Decidido (16/11/2026), no PR 2 do refinamento de campos:** conversões que o README não detalhava. (a) d5, i10, i6, s7 e s9 seguem a regra da o1: vazio fica vazio; "não", "não existe" e "ninguém" viram "Não"; outro texto vira "Sim", e em d5 e i10 o texto vira o complemento. (b) c2 → o2 vazia só nos valores com par: "Time interno da Aegea" → "Equipe interna da Aegea"; "Fábrica de software contratada" → a opção de mesmo nome; os outros ficam na c2 retirada. (c) o8 "Não se aplica (interno)" fica gravada como foi dada. (d) i12 com teste nos 12 meses anteriores à data da resposta dela leva a i5 a "Sim", mesmo que a i5 dissesse "Não"; "Responsabilidade do fornecedor (SaaS)" não é trocada | decidido | dono do produto |
| P25 | **Dispensa por hospedagem.** O README cria `pergunta_dispensa.por = 'hospedagem'`, mas não diz se vale quando o ativo roda **só** nela ou quando ela é **uma** das hospedagens. Nenhuma pergunta usa ainda | provisório: só quando é a única (`perguntas.motivo_da_dispensa`) | dono do produto |
| P26 | **Decidir reclassificação de ativo descontinuado.** A ficha descontinuada esconde "Aprovar" e "Recusar" (PR 1), mas `POST /api/reclassificacoes/{pid}/decisao` ainda aceita a decisão de um pedido pendente de um ativo descontinuado | aberto: o back aceita como antes | dono do produto |
| P27 | **Restrita por papel, não por bandeira.** O README define `restrita_a` como lista de papéis (Arquitetura, Plataforma); o resto das permissões lê bandeiras. Um papel Segurança para s6, s8 e t2 entra no PR 7 | segue o README: códigos de papel em `pergunta.restrita_a` | dono do produto |
| P28 | **o2: gestão ou quem construiu?** A gestão (fornecedor, compartilhada, isolada) já derivava a o2; o PR 3 deriva também de `quem` (fábrica; TI em solução desenvolvida). O README não diz qual vence | provisório: a gestão vem antes (`derivados._sustentacao`) | dono do produto |
| P29 | **s3 no ativo híbrido (SaaS + Azure).** "Não é SaaS" pode ser "não roda no SaaS" ou "não roda só no SaaS" | provisório: vale para quem não roda só no SaaS; o s2 continua exigindo nenhum SaaS, como o README diz | dono do produto |
| P30 | **Herança na Camada 1 (onde roda, tecnologias de base).** | **resolvida no PR 5**: onde roda continua copiado do principal ou da plataforma no registro (P20, PR 4), e as tecnologias de base não se aplicam a módulo, extensão, dados e low-code | — |
| P31 | **Herança de dados e low-code** depende da ligação com a plataforma pela ferramenta, que hoje só a automação (`a3`) cria. O campo "Ferramenta" do registro é do PR 4 | **resolvida no PR 4**: a ferramenta do registro grava a ligação (`registro:ferramenta`) | — |
| P32 | **Módulo herda a gestão do pai?** O README (PR 4) pedia pular o passo da gestão no módulo | **decidida em 17/11/2026 pelo dono do produto: não.** "Isso não necessariamente é verdade, então pode deixar livre": o módulo escolhe a gestão | dono do produto |
| P33 | **A `a3` (ferramenta da automação) e a ferramenta do registro.** O README move a `a3` da Camada 1 para o registro. A `a3` é uma lista de produtos (Power Automate, UiPath, script agendado) que liga pela tabela de provedores; a do registro é um ativo do inventário | provisório: as duas convivem. O registro grava a do inventário; a `a3` segue na Camada 1 da automação até o PR 5, que decide como a ferramenta se edita depois do registro | dono do produto |
| P34 | **Produto digital em quem não é mais perguntado.** Produto de mercado, dados e extensão que já eram produto digital pelas três respostas | provisório: a marca fica como está (nenhum dado apagado); só a desenvolvida é perguntada daqui em diante | dono do produto |
| P36 | **Sistemas que usam o componente no pedido de reclassificação.** O pedido espera a Arquitetura e não guarda ligações | provisório: o pedido recusa o campo (422) e a tela não o mostra; depois da aprovação, as ligações se declaram em Dependências. Concluir a classificação da fila aceita e liga na hora | dono do produto |
| P37 | **Ferramenta editável na Camada 1 (P33).** O README pede a ferramenta do registro na Camada 1, só para edição | pendente: a ligação do registro (`registro:ferramenta`) ainda não tem tela de edição; para trocar, o ativo pede reclassificação ou a ligação se ajusta em Dependências | dono do produto |
| P38 | **Camada 1 salva sozinha?** O README (PR 6) pede um só jeito de salvar, a cada resposta. A Camada 1 tem responsáveis, torre, N2 e listas, que gravam juntos e com versão | provisório: a Camada 1 continua com o botão Salvar, e depois de salvar o editor segue para a camada seguinte, como as outras | dono do produto |
| P39 | **"Ver ficha completa" no cartão de leitura: para quem?** O README diz "para quem tem permissão" | provisório: o link aparece para quem não edita a ficha mas tem outra permissão nela (pedir reclassificação, definir responsáveis, aceitar exceção, resolver divergência ou concluir a classificação); o papel Leitura fica só com o cartão | dono do produto |
| P40 | **Confirmar a proposta sem mudá-la.** Sem as caixas "Confirmo" (PR 5), a proposta do registro (onde roda, funções) só vira confirmada quando alguém muda o campo | provisório: a proposta não pesa na completude (o que veio do registro não conta, §5.1); só o indicador "confirmadas pelo responsável" da Avaliação a vê. Confirmar sem mudar pede uma ação própria na tela | dono do produto |
| P41 | **Papel Segurança.** As perguntas `s6`, `s8` e `t2` são restritas a Arquitetura e Plataforma (PR 2); o README pede um papel Segurança no futuro | a criar: papel novo com `restrita_a` dessas perguntas | dono do produto |
| P42 | **Leitura automática depende da claim `groups`.** O app do Entra precisa emitir `groups` no `id_token` (ou o login teria de consultar o Graph) | infraestrutura: configurar o token; sem isso, ninguém recebe Leitura sozinho e o comportamento é o de antes | infra |
| P35 | **"Quem construiu" no componente e nos dados.** Na ordem da regra, a pergunta vem depois do uso, que já decide essas naturezas | provisório: a pergunta some para eles, como a do uso some quando as anteriores decidem | dono do produto |
| P10 | **Prazo do selo**: 12/12/6 meses contados da aprovação, sem tolerância. Avisar 30 dias antes por e-mail? | sem e-mail (não há serviço de envio na infra); só destaque na tela | Aegea |

## Decisões técnicas

| # | Pendência | Provisório | Quem decide |
|---|---|---|---|
| T1 | **Contrato com o front.** O front foi escrito em paralelo e o contrato de `API.md` é sugerido | reconciliar etapa a etapa (aviso no topo de `API.md`) | dev do back + dev do front |
| T2 | **Integração com a CMDB (ServiceNow).** Hoje é só o código digitado | só o campo; nenhuma chamada externa | Aegea |
| T3 | **Exportação do inventário.** Não está claro se o front tem o botão | rota `GET /api/exportacoes/inventario.xlsx` com trilha; não implementar sem confirmar | dev do front |
| T4 | **Evidências: limite e tipos.** Decisão do dono do produto (06/11/2026): até 500 MB em casos extremos, com a infra ajustada para isso; planilhas até 25 MB | `BLOB_TAMANHO_MAXIMO` = 500 MB e `BLOB_TAMANHO_MAXIMO_DA_PLANILHA` = 25 MB; PDF, imagens, DOCX, XLSX. O back grava em partes e não segura conexão do banco. A infra precisa acompanhar: `client_max_body_size` do nginx, tempo limite do ingress e disco temporário do contêiner. Se o envio pela API não couber nisso, avaliar envio direto ao Blob | Segurança + dono da infra |
| T5 | **Divergências por heurística de texto.** A evidência "sustentado por terceiro" lê texto livre do Q2 da carga (lista de nomes de fornecedor) | aplicar só a `respostas_q2` e a `o2` com opção fechada; a lista de termos em dicionário | Peers |
| T6 | **Proposta de radar no cadastro** (`COMP_MATRIZ`/`COMP_CFG` do protótipo) | portar a regra do protótipo como "Proposta Peers", sempre com confirmação | Arquitetura |
| T8 | **Resolvido (07/11/2026):** ao registrar o provedor, `ligacoes_por_resposta.ligar_respostas_anteriores` cria as ligações das respostas já gravadas, com a mesma fonte (`resposta:<pergunta>`), e elas somem quando a resposta muda | resolvido | — |
| T9 | **Capacidade da infra para 200 pessoas em paralelo.** Medido na etapa 0, uma réplica em `GET /api/eu`, pela sessão real, com 200 usuários a uma requisição a cada 3 s: 0,25 vCPU deu p95 de 47 s e 32% de erro; 0,5 vCPU, 284 ms e 0%; 1 vCPU, 28 ms e 0%. Medido na etapa 9, telas reais com 300 ativos sintéticos e 5% das visitas salvando: 1 vCPU, 174 ms e 0%; 0,5 vCPU, 1,18 s e 0%, acima da meta (`carga/LEIA-ME.md`) | **1 vCPU**, decisão do dono da infra (06/11/2026), que altera o Terraform; medir de novo no Azure, na etapa 11 | dono da infra |
| T7 | **Notificação de reclassificação pendente para a Arquitetura** | só a caixa `GET /api/reclassificacoes?situacao=pendente` | Aegea |
| T13 | **Leituras sobre a base em memória, não com `filtros_sql`.** Selo, completude, suporte e divergências são calculados em Python pelas mesmas funções da ficha; traduzi-los em SQL criaria uma segunda conta. A base é lida inteira, em número fixo de consultas (`base_do_inventario`), e `dominio/inventario.Recorte` é o único filtro. Por isso a tela sem cache faz cerca de 30 consultas, e não uma: o número é fixo e não cresce com os ativos. Vale enquanto o inventário for de centenas de ativos | decidido na etapa 9; reabrir se passar de alguns milhares | dev do back |
| T14 | **Cache das telas (`cache_de_leituras`).** Sem ele, 1 vCPU serve 4 pedidos por segundo. Depois de salvar, as telas podem atrasar até 3 s na mesma réplica e até 10 s na outra; a ficha mostra na hora. `LEITURAS_CACHE_SEGUNDOS` e `LEITURAS_PISO_SEGUNDOS` ajustam, sem mudar o Terraform | decidido na etapa 9; a medição está em `carga/LEIA-ME.md` | dono do produto confirma |
| T15 | **Busca sem `pg_trgm`.** §13.6 cita trigrama; a busca compara texto normalizado (sem acento e caixa) sobre a base em memória, então não tolera erro de digitação. O trigrama segue no aviso de nome parecido do registro | provisório | dono do produto |
| T16 | **Avaliação: quatro grupos ou seis atividades.** §13.5 diz "quatro grupos do IT Score"; `cobertura()` do protótipo e a tela do front usam 6 atividades ("6 das 25 atividades"), com dois objetivos. §13.5 também manda portar as linhas de `cobertura()` uma a uma | seguem as 6 atividades, com o campo `objetivo`. Desvio do protótipo: o indicador de SLA não conta quem a ficha dispensa de `o8` | dono do produto |
| T12 | **`ajustes/front/nginx-proxy-api.conf.snippet` da infra diz `proxy_request_buffering off`.** O nginx do front usa `on`, porque `off` quebrou upload ao atravessar o ingress no painel reputacional | vale o `nginx.conf` do front; corrigir o snippet | dono da infra |

## Divergências entre fontes encontradas ao escrever este pacote

| # | Onde | O que diverge | Vale |
|---|---|---|---|
| D1 | `.env.example` do back-reputacional × infra | o exemplo de lá tem `ENTRA_CLIENT_SECRET`; a infra proíbe | a infra: sem client secret |
| D2 | `docker-compose.yml` de lá × infra | lá é Postgres 18; a infra é 17 | 17 |
| D3 | protótipo × back | o protótipo pede o nome de quem registra, cadastra e aprova; o back usa a sessão | a sessão |

## Suspensas enquanto não houver carga (`docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` §4)

P5, P9, a divergência `tol-q2` (§8.4 das regras), as origens `padrao` e `carga`, e os
problemas dos arquivos de carga: triagem `declarada` e origem `exemplo` em um ativo de exemplo,
fonte vazia em uma tecnologia, radar vazio em 2 tecnologias, `gestao_confirmada = true` em
145 ativos e os campos sem destino (`vinculos_de_funcao`, `bp`, `observacao`, `validado`).
