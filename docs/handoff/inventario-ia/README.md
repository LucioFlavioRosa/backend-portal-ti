# Inventário de Agentes de IA: especificação

Esta pasta é a especificação da aba **Inventário de Agentes de IA** do Portal de TI: os exports do
Microsoft 365 Copilot e do Copilot Studio entram pela tela, o original vai para o Blob e o conteúdo
para o Postgres. O que o portal mostra são a visão geral, os temas, a lista, a ficha, os alertas e
três ações de governança.

O pacote veio de fora do portal e foi copiado como chegou. **Onde ele diverge do padrão do portal,
vale o portal**, e cada divergência está em `../PENDENCIAS.md`, seção *Inventário de Agentes de
IA*. Os documentos do portal apontam para cá: `../API.md`, `../MODELO-DE-DADOS.md`,
`../REGRAS-DE-NEGOCIO.md` §16, `../PERFIS-E-PERMISSOES.md` §7, `../PLANO-DE-TESTES.md` §3.16 e
`../PLANO-DE-ENTREGA.md` (etapas IA-0 a IA-9).

## Ordem de leitura

| # | Arquivo | Para quê |
|---|---|---|
| 1 | `01-contexto-e-escopo.md` | objetivo, perfis, escopo, glossário e dados pessoais |
| 2 | `02-telas-e-comportamento.md` | cada tela e o destino de cada clique |
| 3 | `03-arquivos-de-entrada.md` | os nove tipos de arquivo: colunas, conversões e armadilhas |
| 4 | `04-modelo-de-dados.md` | tabelas, ligações e a visão `vw_item` |
| 5 | `05-regras-de-negocio.md` | origem, recorte, responsável, alertas, lacunas e indicadores |
| 6 | `06-upload-e-importacao.md` | a página Arquivos e o caminho arquivo → Blob → Postgres |
| 7 | `07-api.md` | resumo das rotas; o contrato está em `contrato/openapi.yaml` |
| 8 | `08-frontend.md` | rotas, gráficos, formatos e acessibilidade (para o front) |
| 9 | `09-plano-e-aceite.md` | os critérios CA-01 a CA-29 e o resultado esperado das fixtures |
| 10 | `10-pendencias-e-riscos.md` | as pendências P1 a P14 do pacote e os riscos |

## O que mais está aqui

| Caminho | Conteúdo |
|---|---|
| `banco/schema.sql`, `banco/visoes.sql`, `banco/consultas.sql` | o DDL, as visões e uma consulta por tela, em PostgreSQL. São desenho: a migration real segue `../MODELO-DE-DADOS.md` (sem schema `inv_ia`, prefixo `ia_`) |
| `contrato/openapi.yaml` | o contrato do pacote; o do portal sai do `app.openapi()` |
| `referencia/parser_referencia.py` | as regras de leitura dos nove arquivos como especificação executável. Não é código a copiar: o domínio tem um motor de leitura e uma especificação de colunas por tipo. A cópia tem o estilo ajustado ao `ruff check .` do CI (quebra de linha, nomes de variável); a saída é idêntica à do original nos nove fixtures |
| `referencia/valores-de-conferencia.json` | os números esperados com os exports reais de 24/11/2026, só agregados. Os quatro nomes de ambiente de `consumo_dia_por_ambiente` foram trocados por `ambiente-1` a `ambiente-4`; a ordem e os valores são os originais |
| `../../../tests/fixtures/inventario_ia/` | um arquivo sintético por tipo e o resultado esperado em `esperado.json` |

## O que não veio para o repositório

- **O protótipo HTML** do pacote: tem nomes e descrições reais de agentes (P13). Fica na pasta
  local do pacote, para consulta de comportamento. Não se copia nem se cita nome de agente dele.
- **O `PROMPT_CLAUDE_CODE.md`** e o `PLANO_DE_REUSO.md` que ele pedia: o plano de reúso foi
  feito uma vez, na entrega, e as decisões dele estão em `../PENDENCIAS.md`.
- **Os exports reais**: trazem e-mails e instruções de agentes. Nenhum teste usa dado real; a
  conferência com eles (CA-12 e CA-13) é manual e fora do CI.
