# 06 · Decisões já tomadas

Não reabra. Se o código ou a especificação mostrarem que uma delas é impossível, pare **naquele ponto**, escreva
a evidência e siga com o resto (`entrega`, passo 6).

| # | Decisão | Por quê |
|---|---|---|
| RU-D1 | O registro único estende `POST /api/ativos` com blocos opcionais; não há rota nova nem encadeamento de chamadas no front | A especificação já diz que a rota grava tudo numa transação; várias chamadas deixariam ativo pela metade |
| RU-D2 | A transação reaproveita o miolo de `editar_paisagem`, `responder` e `manter_dependencias.salvar`, extraído sem mudar o comportamento público deles | Uma regra, um lugar. Duplicar as conferências as faria divergir |
| RU-D3 | Nenhuma migration, nenhuma tabela ou coluna, nenhuma biblioteca nova | `CLAUDE.md` (perguntar antes); o `entrega` para diante de migração. Campo do HTML sem destino fica sem destino |
| RU-D4 | **Vale o que está implementado hoje** sempre que o HTML discordar do back ou do front. A dúvida vai para `PENDENCIAS.md` e para o relatório final | Pedido do dono do produto para esta rodada |
| RU-D5 | A natureza é calculada pelo servidor; o "tipo declarado" do HTML é só comparação na tela | `REGRAS-DE-NEGOCIO.md` §2 e `CONTEXT.md`: o front não decide natureza |
| RU-D6 | O ativo entra sempre `em-uso`; o registro não pergunta situação | P76 (daily de 19/11/2026) |
| RU-D7 | A torre é opcional no registro, dentro do escopo de quem registra | P14 |
| RU-D8 | Quem registra vira responsável técnico (e owner, se tiver conta) | `PERFIS-E-PERMISSOES.md`; trocar o técnico tiraria o direito de editar de quem registrou |
| RU-D9 | "Tecnologias de base" não aparece no registro | MVP (`tecnologiasNaFicha()` falso) e `TECNOLOGIAS_NA_COMPLETUDE=false` (P88) |
| RU-D10 | Opções, textos e dispensas das perguntas do catálogo vêm do back (`GET /api/perguntas`, dicionários); o front não digita opções | Uma fonte da verdade; o catálogo muda sem mexer na tela |
| RU-D11 | A triagem tem **quatro** respostas, todas dadas pela pessoa; "Não sei" conta como "não" (P1) | Contrato de `RegistroDeAtivo.triagem` e P1 |
| RU-D12 | Os modos `confirmar` e `reclass` do `RegistroAtivo` não mudam | Fora do pedido; usam outras rotas |
| RU-D13 | Pós-envio igual ao de hoje: toast, fecha, navega para a ficha. Não existe o fluxo "A validar", e-mail ao owner nem ao líder | Não há serviço de e-mail (P10) nem estado "A validar" no modelo |
| RU-D14 | Etapas empilhadas, sem push, sem PR, sem tag, sem merge | Pedido do dono do produto; ele abre os PRs |

## Não funcionais

- **Desempenho:** uma transação, uma montagem de ficha (não uma por bloco). Sem consulta nova por linha: nada de
  N+1 nos blocos novos (use consultas em lote como o resto do back).
- **Segurança:** a mesma superfície de hoje; nada de segredo; `acesso_suporte_url` só http(s) sem credencial;
  pergunta restrita conferida no servidor, não só escondida na tela; texto do usuário nunca vira HTML.
- **Limites:** os de hoje (`nome` 200, `descricao` 4000, `funcoes` 200, `hospedagens` 10, `sistemas_que_usam`
  50). `ligacoes`: o teto de `DependenciasEdicao` se existir, senão 50 (registre pendência `decisao`).
- **Acessibilidade:** a de hoje: `04-regras-da-tela.md`.
- **Compatibilidade:** quem chama a rota com o corpo antigo continua funcionando (CA-203).

## Como o código deve ficar (para o `quality-gates`)

- Camadas do `CLAUDE.md`: `api → casos_de_uso → dominio`; `esquemas/` para os modelos; rota sem regra.
- Um arquivo por operação em `casos_de_uso/`, com verbo do negócio. Se `registrar_ativo.py` ficar grande, o
  registro completo mora num arquivo novo que chama `registrar`.
- Docstring em toda função, método e classe pública nova, no modelo do `AGENTS.md` (primeira linha com
  sinônimos; `Args`/`Returns`/`Raises` só quando dizem algo; **nunca** histórico ou decisão no docstring).
- Decisões e mudanças vão em `docs/historico.md` (back) e `frontend/docs/historico.md` (front), uma entrada
  nova no topo por etapa, no formato `AAAA-MM-DD | área | o que mudou | por quê | PR ou commit`.
- Nomes de arquivo, função, tabela e coluna em português, sem acento, com o nome do `CONTEXT.md`.
- Não altere `quality-gates.toml`, os contratos de arquitetura nem a chamada do pipeline para fazer um gate
  passar.
