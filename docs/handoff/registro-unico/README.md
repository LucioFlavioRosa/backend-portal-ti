# Registro de ativo em fluxo único: especificação

Esta pasta é a especificação do **registro de ativo em fluxo único**: o modal de oito passos do
protótipo substitui o registro em duas partes (o modal de triagem e depois a ficha a completar), e
`POST /api/ativos` passa a gravar, numa transação só, o ativo, a paisagem da Camada 1, as respostas
das camadas 2 a 5 e as ligações de dados.

O pacote veio de fora do portal e foi copiado como chegou. **Onde ele diverge do que está
implementado, vale o implementado** (`06-decisoes-ja-tomadas.md`, RU-D4), e cada divergência está em
`../PENDENCIAS.md`, seção *Registro de ativo em fluxo único* (série `RU-P`). Os documentos do portal
apontam para cá: `../API.md` (registro), `../REGRAS-DE-NEGOCIO.md` (registro),
`../PLANO-DE-TESTES.md` §3.17 e `../PLANO-DE-ENTREGA.md` (etapas RU-0 a RU-2).

## Ordem de leitura

| # | Arquivo | Para quê |
|---|---|---|
| 1 | `01-visao-e-escopo.md` | o problema, o que entra, o que fica igual e as etapas |
| 2 | `02-mapa-de-campos.md` | cada campo do protótipo e o seu destino na API |
| 3 | `03-contrato-da-api.md` | o corpo estendido de `POST /api/ativos` e a transação |
| 4 | `04-regras-da-tela.md` | o modal (lado do front) |
| 5 | `05-criterios-de-aceite.md` | CA-201 a CA-216 (back) e CA-231 a CA-246 (front) |
| 6 | `06-decisoes-ja-tomadas.md` | RU-D1 a RU-D14 e os requisitos não funcionais |
| 7 | `07-fora-do-escopo.md` | o que não se faz nesta mudança |
| 8 | `08-duvidas.md` | D-01 a D-26: o que o protótipo pede, o que existe e o que se assumiu |

O protótipo (`html/` do pacote, citado como `../html/`) **ficou fora do repositório**: ele traz
nomes de pessoas da organização, e o handoff do portal não guarda dado real. Quem precisa dele
consulta o pacote original.

## Onde o pacote já diverge do código

| No pacote | No portal | Pendência |
|---|---|---|
| `03`, regra 1 e CA-205: campo de natureza recusado | ignorado, como todo campo desconhecido do registro (P82) | RU-P3 |
| `03`, "Respostas": ativo inexistente na ligação é 404 | 422, a frase de `PUT /dependencias` | RU-P4 |
| `03`, regra 4: teto de ligações | 50, decisão provisória | RU-P2 |
| `08`, D-20: um evento de histórico por bloco | o `registrado`, o `profundidade_elevada` quando a criticidade eleva, e a trilha | RU-P5 |
| `03`, regra 3: respostas das camadas 2 a 5 | a `a3` (plataforma, Camada 1) é recusada: o registro já tem `ferramenta_id` | RU-P8 |
