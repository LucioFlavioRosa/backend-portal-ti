# 01 · Visão e escopo — Registro de ativo em fluxo único

> Pacote entregue ao Claude Code (back e front) para desenvolver com o kit, **até o PR sem abri-lo**.
> Leia os oito arquivos desta pasta antes de planejar. O HTML do protótipo está em `../html/`.

## O problema

Hoje registrar um ativo tem duas partes:

1. um modal de seis passos (Identificação, Natureza, Gestão, Alcance, Profundidade, Prévia da ficha), que
   inclui a triagem e termina em `POST /api/ativos`;
2. depois, na ficha, a pessoa ainda precisa preencher o resto (responsáveis, criticidade, tolerância,
   suporte, respostas das camadas 2 a 5, dependências), com várias gravações separadas.

Essas duas partes quebram o fluxo de quem registra.

## O que se quer

Um **modal único**, o do protótipo `../html/prototipo-original.html`:

- oito passos: Identificação, Responsáveis, Criticidade (a triagem mora aqui), Funções de negócio, Suporte e
  continuidade, Tecnologia e acesso, Integrações e **Revisão**;
- a Revisão é a conferência: banner de tudo certo ou do que falta, painel "tipo declarado × calculado", as
  respostas da triagem com "Ver em …", um cartão por passo (Completo ou "N faltando", com Editar/Completar);
- **Enviar** grava tudo de uma vez, numa transação só; ao terminar, a pessoa cai na ficha do ativo já
  registrado, como hoje;
- não existe mais a triagem como etapa separada, nem a ficha a completar logo depois.

Esse modal **substitui** o modal atual no modo `novo` (botão "Registro de ativo" do cabeçalho).

## A regra-mãe desta mudança

Esta mudança troca a **forma** de registrar, não as **regras**. Por isso:

1. O HTML manda na **aparência e na ordem das perguntas**: passos, textos de ajuda, revisão, contagem de
   obrigatórias.
2. O back e o front de hoje mandam em **dados, vocabulário, regras de negócio, permissões e mensagens**.
3. Em qualquer desacordo entre o HTML e o que está implementado, **vale o que está implementado hoje**. Não
   pare para perguntar: adote o comportamento de hoje, registre a dúvida (`08-duvidas.md` mostra as já
   conhecidas) em `docs/handoff/PENDENCIAS.md` (back) ou `frontend/docs/PENDENCIAS.md` (front) e traga a lista
   no relatório final.
4. Nada de resposta inventada (`CLAUDE.md`, "Nenhuma resposta é inventada"). O que a pessoa não respondeu
   fica sem resposta, ou "Não sei", ou um derivado marcado com a sua origem (`REGRAS-DE-NEGOCIO.md` §6).

## O que entra

- **Back:** o corpo de `POST /api/ativos` ganha blocos opcionais (paisagem da Camada 1, respostas das camadas 2
  a 5, ligações de dados). O servidor grava tudo na mesma transação, reaproveitando as regras que hoje vivem em
  `editar_paisagem`, `responder` e `manter_dependencias.salvar`. Detalhe em `03-contrato-da-api.md`.
- **Front:** o modal novo, os passos, a Revisão, o envio e a troca do modal antigo no modo `novo`. Detalhe em
  `04-regras-da-tela.md`.
- **Documentação:** especificação na base de cada repositório, critérios de aceite como cenários dos planos de
  teste, pendências, histórico.

## O que fica igual (não mexa)

- Os modos `confirmar` (concluir a fila de classificação) e `reclass` (reclassificar) do `RegistroAtivo.tsx`,
  que reaproveitam o modal antigo.
- As rotas de pré-checagem `POST /api/registro/identificacao`, `/funil` e `/profundidade`.
- As rotas da ficha (`PATCH /paisagem`, `PUT /funcoes`, `PUT /hospedagem`, `PUT /respostas/{id}`,
  `PUT /dependencias`) e o seu comportamento.
- O banco: **nenhuma migration** (o `entrega` manda parar diante de migração; aqui ela não é necessária).
- As bibliotecas: nenhuma nova em nenhum dos dois repositórios.
- A MVP flag `VITE_MENU_MVP` e o par `TECNOLOGIAS_NA_COMPLETUDE` (P88): "Tecnologias de base" segue fora.

## Etapas (uma etapa é um PR; nenhum PR é aberto nesta rodada)

| Etapa | Repositório | O que entrega | Depende de |
|---|---|---|---|
| RU-0 | back | **Pacote na base**: esta especificação em `docs/handoff/registro-unico/`, as etapas e os critérios nos planos, as pendências iniciais. Sem código | — |
| RU-1 | back | **Contrato e regras**: modelos de entrada em `esquemas/`, regras puras em `dominio/` com teste sem banco | RU-0 |
| RU-2 | back | **Caso de uso e rota**: o registro completo numa transação, a rota, os testes de permissão e de atomicidade, `API.md`, o OpenAPI exportado | RU-1 |
| RU-F1 | front | **Base**: schema da API regenerado, estado do modal e regras puras (`lib/`), hook de envio, testes de unidade. Sem tela | RU-2 do back |
| RU-F2 | front | **Passos**: o modal e os passos 1 a 7 | RU-F1 |
| RU-F3 | front | **Revisão e troca**: passo 8, envio, erros, substituição do modal no modo `novo`, remoção do que ficou sem uso, testes e e2e | RU-F2 |

Cada etapa faz o ciclo completo do `entrega` (perguntas, plano, implementação, revisão, relatório) e termina
em **branch local com commits**, com o título e o corpo do PR prontos num arquivo. Como as etapas dependem
umas das outras e nenhuma será mesclada durante a rodada, **a branch de cada etapa sai da anterior** (empilhe).
Isso contraria a prática "um PR por etapa, a partir da main atualizada" do `PLANO-DE-ENTREGA.md`: registre uma
pendência do tipo `decisao` dizendo que a ordem de abertura dos PRs é RU-0, RU-1, RU-2 e que cada um deve ser
rebaseado na `main` quando o anterior for mesclado.

## Como o varrimento do `esclarecimento` deve ler este pacote

Todas as oito categorias estão respondidas por escrito; leia as colunas abaixo antes de perguntar à pessoa.

| Categoria | Resposta | Onde |
|---|---|---|
| Escopo | Claro: modal único substitui o modo `novo`; `confirmar` e `reclass` ficam | este arquivo, `07-fora-do-escopo.md` |
| Dados | Claro: cada campo do HTML tem destino, ou "sem destino" com a decisão tomada | `02-mapa-de-campos.md`, `03-contrato-da-api.md` |
| Telas e fluxos | Claro: passos, dispensas, revisão, envio, erros, sucesso | `04-regras-da-tela.md` |
| Não funcionais | Claro: uma transação; sem migration; sem biblioteca nova; acessibilidade como a de hoje; limites iguais aos de hoje | `06-decisoes-ja-tomadas.md` |
| Integrações | Claro: só as rotas que já existem, mais a rota estendida | `03-contrato-da-api.md` |
| Bordas | Claro: falha no meio, duplo clique, sessão que expira, versão, perfis | `03-contrato-da-api.md`, `04-regras-da-tela.md` |
| Termos | Claro: vocabulário do `CONTEXT.md` vale; o HTML usa "cadastro/aplicação/tipo/capabilities" | `06-decisoes-ja-tomadas.md` |
| Critérios | Claro: CA-201 a CA-216 (back) e CA-231 a CA-246 (front), numerados como o `criterios.py` lê (`CA-<número>`) | `05-criterios-de-aceite.md` |

Se, mesmo assim, algo ficar **Parcial** ou **Ausente**, não pergunte: adote o que existe hoje, escreva a
assunção no plano e acrescente a dúvida em `08-duvidas.md` do relatório final.
