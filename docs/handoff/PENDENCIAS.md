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
| P13 | **Decidido (06/11/2026):** extensão feita pela Aegea informa tecnologias de base, como dizem as regras; o protótipo dispensava (`completude._tecnologias_nao_se_aplicam`) | decidido | Lucio |
| P14 | **Decidido (06/11/2026):** a torre é opcional no registro, dentro do escopo de quem registra (`politica.exigir_torre_ao_registrar`) | decidido | Lucio |
| P15 | **Decidido (06/11/2026):** reativar um ativo descontinuado pede o mesmo que desativar: `define_responsaveis` e a torre no escopo. Quem só edita recebe 403 | decidido | Lucio |
| P16 | **O provedor de `provedor_por_resposta` precisa ter o `codigo` certo.** O código sai do nome: "Microsoft Entra ID" vira `microsoft-entra-id`, e o mapa espera `microsoft-entraid`. Sem coincidir, a resposta grava e a ligação não nasce, sem aviso. E quem respondeu antes de o provedor existir só ganha a ligação ao salvar a resposta de novo | o mapa é o do protótipo (`IDP`); recalcula ao salvar a resposta | Aegea |
| P17 | **Decidido (06/11/2026):** só o radar decidido pela Arquitetura barra ativo novo, e a proposta `proibido` não barra; a exceção pode ser aceita antes de a tecnologia estar ligada; `n_ativos` não conta ativo desativado, mas o detalhe da tecnologia lista todos | decidido | Lucio |
| P18 | **Correção que muda a classificação.** Responder o outro valor na triagem e mudar a gestão viram pedido de reclassificação, com a justificativa gerada. O pedido guarda a divergência: ela fica resolvida enquanto ele vale e reabre se for recusado | decidido | Peers |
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
| T8 | **Ligação com provedor cadastrado depois da resposta** (`provedor_por_resposta`) | a ligação só nasce quando a resposta é salva de novo | Arquitetura |
| T9 | **Capacidade da infra para 200 pessoas em paralelo.** Medido na etapa 0, uma réplica em `GET /api/eu`, pela sessão real, com 200 usuários a uma requisição a cada 3 s: 0,25 vCPU deu p95 de 47 s e 32% de erro; 0,5 vCPU, 284 ms e 0%; 1 vCPU, 28 ms e 0%. As telas reais serão mais pesadas | **1 vCPU**, decisão do dono da infra (06/11/2026), que altera o Terraform; medir de novo nas etapas 9 e 11 | dono da infra |
| T7 | **Notificação de reclassificação pendente para a Arquitetura** | só a caixa `GET /api/reclassificacoes?situacao=pendente` | Aegea |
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
