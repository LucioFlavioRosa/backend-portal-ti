# Pacote de handoff — back do Portal de TI / Mapa de Tecnologia (Aegea)

> O repositório é `backend-portal-ti`. As decisões posteriores ao pacote estão em
> `docs/superpowers/specs/2026-11-06-back-portal-ti-design.md`, que prevalece sobre estes arquivos. O protótipo, os arquivos de carga,
> `organizacao-n2.json` e `qa-do-prototipo.js` têm dados reais e ficam fora do
> repositório, na pasta local do handoff.

Este pacote descreve o **back-end em FastAPI** que atende todas as telas e
regras do protótipo navegável (v55). Ele roda na infraestrutura descrita em
`infra-painel-tecnologia` (Terraform, Azure Container Apps) e segue a
estrutura de pastas do `back-reputacional`.

O front já existe (escrito em paralelo). **O back não recria telas**: ele
guarda os dados, aplica as regras e entrega à tela o que ela precisa para
desenhar. Toda conta (classificação, profundidade, completude, divergências,
selo, situação de suporte, simulação de impacto, cobertura) é do servidor.

## Como usar

1. Crie o repositório `back-painel-tecnologia`.
2. Copie esta pasta para `docs/handoff/` dentro dele.
3. Copie `CLAUDE.md` e `CONTEXT.md` para a **raiz** do repositório.
4. Abra o Claude Code na raiz e cole o conteúdo de `PROMPT-CLAUDE-CODE.md`.
5. Em cada PR, rode a revisão do Codex com `PROMPT-REVISAO-CODEX.md`.

## Ordem de leitura

| # | Arquivo | Para quê |
|---|---|---|
| 1 | `CONTEXT.md` | o vocabulário. Back e front usam os mesmos nomes |
| 2 | `ARQUITETURA.md` | pastas, camadas, o que se reaproveita do back-reputacional, como encaixa na infra |
| 3 | `REGRAS-DE-NEGOCIO.md` | **documento principal**: as regras, com critério de aceite |
| 4 | `MODELO-DE-DADOS.md` | tabelas e migrations |
| 5 | `API.md` | as rotas, tela a tela |
| 6 | `PERFIS-E-PERMISSOES.md` | quem pode o quê. É a falha que o QA do protótipo encontrou (cenário I8) |
| 7 | `CARGA-INICIAL.md` | como os 163 ativos e o catálogo entram no banco |
| 8 | `PLANO-DE-TESTES.md` | os 76 cenários do QA do protótipo convertidos em testes |
| 9 | `PLANO-DE-ENTREGA.md` | a sequência de PRs e o que conta como pronto |
| 10 | `PENDENCIAS.md` | o que a especificação não decide. **Pergunte; não invente** |

## O que mais está aqui

```
referencias/
  perguntas.json             as perguntas das Camadas 2 a 5, do registro e da triagem
  vocabularios.json          naturezas, gestões, camadas, hospedagens, radar etc.
  regras-do-prototipo.js     o código das funções de regra do protótipo
  mapa-de-capabilities.json  as 103 funções de negócio (fonte: mapa de processos Aegea)
inventario-ia/               a especificação do Inventário de Agentes de IA, um módulo à parte,
                             com a própria ordem de leitura (inventario-ia/README.md)
registro-unico/              a especificação do registro de ativo em fluxo único (o modal de
                             oito passos e o POST /api/ativos completo), com a ordem de leitura
                             em registro-unico/README.md
```

**Hierarquia das fontes, quando discordarem:**

1. `REGRAS-DE-NEGOCIO.md`;
2. o comportamento do protótipo;
3. `regras-do-prototipo.js`.

Se dois deles discordarem, a divergência vira uma linha em `PENDENCIAS.md`.
Ela não é resolvida no código.

Os pacotes que vieram de fora (`inventario-ia/`, `registro-unico/`) seguem outra regra: onde
divergem do portal, vale o portal, e a divergência fica na seção deles em `PENDENCIAS.md`.

## Três restrições que não se negociam

1. **O levantamento é feito só por formulário.** Não há descoberta automática
   e não há IA. O sistema nunca preenche resposta que uma pessoa não deu. A
   exceção são os *derivados* (`REGRAS-DE-NEGOCIO.md` §6), que vêm de outra
   resposta da mesma pessoa e ficam marcados com a origem.
2. **A classificação acontece só na entrada.** Para mudar natureza, gestão ou
   profundidade depois, existe um pedido de reclassificação, e quem decide é a
   Arquitetura. A ficha não tem campo para trocar a natureza diretamente.
3. **Nenhum segredo.** Toda comunicação entre serviços Azure é autenticada por
   Entra ID: sem senha, sem chave, sem connection string com segredo, sem
   client secret. Se alguém oferecer um client secret para o SSO, recuse:
   a infra usa Federated Identity Credential (`client_assertion`).
