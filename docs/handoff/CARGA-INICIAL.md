**Adiado.** Nada deste arquivo se aplica agora; ver `docs/superpowers/specs/2026-11-06-back-portal-ti-design.md` §4.

# Carga inicial

O portal não começa vazio: ele recebe o inventário levantado até aqui (163
ativos), o mapa de capabilities, a organização da TI, o catálogo e as
dependências já conhecidas. A carga é um **comando**, não uma rota:

```bash
# comando adiado, ainda não construído: carregar_inventario_inicial \
  --ativos docs/handoff/referencias/carga-normalizada.json \
  --catalogo docs/handoff/referencias/carga-catalogo.json \
  --dependencias docs/handoff/referencias/carga-dependencias.json \
  --capabilities docs/handoff/referencias/mapa-de-capabilities.json \
  --organizacao docs/handoff/referencias/organizacao-n2.json \
  [--simular]
```

`--simular` roda tudo numa transação, imprime a conferência e faz rollback.

## 1. A regra mais importante: a carga não declara nada

A carga é a **proposta da consultoria**, não a palavra do responsável:

- triagem da carga: origem `confirmada` onde havia evidência na ficha e
  `padrao` onde não havia, **nunca** `declarada`;
- gestão da carga: `gestao_confirmada = false` (é "Proposta") nos ativos
  em que o JSON diz isso;
- resposta da ficha vinda do Q2: `origem = carga`;
- natureza da carga: `classificacao_origem = carga`.

Por isso **nenhum derivado de triagem nasce da carga** (§6.1 das regras). É o
erro que o v54 corrigiu.

## 2. Arquivos e campos

`carga-normalizada.json` é o estado do protótipo logo depois de ele carregar,
já com os nomes do back, um objeto por ativo. O mapeamento:

| Campo do JSON | Destino |
|---|---|
| `codigo`, `nome`, `descricao`, `tipo`, `situacao` | `ativo` |
| `torre`, `lider_da_torre`, `n2`, `owner` | `torre` / `n2` (cria se não existir) e `ativo.torre_id`, `n2_id` |
| `responsavel_tecnico`, `responsavel_negocio` | `pessoa` (por nome; e-mail vazio) → `ativo.*_id` |
| `area_principal`, `areas` | `area` + `ativo_area` (a principal marcada) |
| `cmdb_codigo` | `ativo.cmdb_codigo` |
| `criticidade`, `criticidade_origem` | `ativo` |
| `tolerancia_texto`, `tolerancia_origem` | `ativo.tolerancia` (ver §3) |
| `camada_arquitetura`, `hospedagens`, `hospedagem_confirmada` | `ativo`, `ativo_hospedagem` |
| `funcoes`, `funcoes_confirmadas` | `ativo_funcao`, `ativo.funcoes_confirmadas` |
| `natureza`, `natureza_confirmada`, `pai`, `subtipo_extensao`, `parte_de` | `ativo` (o `pai` e o `parte_de` por `codigo`, numa segunda passada) |
| `motivo_da_fila`, `sugestao` | `ativo_evento` tipo `carga_na_fila`, para quem classifica ver por que está na fila |
| `modelo_gestao`, `gestao_confirmada`, `gestao_origem`, `gestao_motivo` | `ativo` + `ativo_evento` com o motivo da proposta |
| `profundidade`, `triagem` | `ativo.profundidade` + `triagem` (vigente) com as origens do JSON |
| `respostas_q2` | `ativo.respostas_q2` (só leitura) |
| `respostas_da_ficha` | `resposta` com `origem = carga` (só as que não são derivadas) |
| `tecnologias` | `ativo_tecnologia` com `origem = carga`, ou `exemplo` se o JSON disser `Exemplo` |

`carga-dependencias.json` traz as ligações:

- `from` → `origem_id`, `to` → `destino_id`;
- `tipo`, `fluxo` e `status` → `situacao`;
- `obs` → `observacao`, `decl` → `declarada_no_ativo`;
- `fonte = carga`.

`carga-catalogo.json` traz o catálogo:

- `tipo`, `fab`, `prod`, `ver`, `padrao`, `est`, `fonte`, `radar` e
  `radarSrc`: a proposta do protótipo grava `radar_fonte = "Proposta"` (`FONTE_DA_PROPOSTA`),
  nunca o texto que o protótipo traz, para a recarga não trazer de volta o nome da
  consultoria que a 0049 tirou (CA-287); a fonte de uma decisão entra como veio;
- versões que vêm como "· release a confirmar" entram com essa versão literal,
  e a duplicidade é conferida pela chave normalizada.

## 3. Tolerância à parada

O inventário traz texto livre ("Mais de 3 dias", "Até 4 h úteis"). A carga:

1. converte em horas pela regra `hrs` do protótipo (imediato = 0; "N semana" =
   168·N; mês = 720; "N dias" = 24·N; "N h" = N);
2. escolhe a opção de `tolerancia_parada` de mesma faixa mais próxima;
3. guarda o texto original em `ativo_evento` (tipo `carga_tolerancia`), para
   ninguém perder o que estava escrito.

Texto que não converte fica sem tolerância (campo em falta), e o caso entra na
conferência.

## 4. Conferência: o comando só termina se bater

Ao fim, o comando calcula, **com as mesmas funções das telas**, e compara com
`conferencia` do JSON:

| Conferência | Esperado (v55) |
|---|---|
| ativos carregados | 163 |
| base em uso (situação ativa) | 152 |
| na fila de classificação | 41 |
| sem responsável técnico, na base | 21 |
| Básica / Intermediária / Profunda | 128 / 31 / 4 |
| dependências | 30 |

Diferença = falha com o relatório da diferença, e rollback.

## 5. Idempotência

Rodar duas vezes não duplica: tudo é casado por `codigo` (ativo), id (função,
torre, N2), chave normalizada (tecnologia) e (origem, destino, tipo)
(dependência). Na segunda rodada, o comando **não sobrescreve** o que uma pessoa
já mudou pela tela, ou seja, linha com `atualizado_em` posterior à carga ou
resposta com origem `declarada`. Ele relata o conflito.

## 6. Antes de produção

Os JSONs são a fotografia do protótipo em 05/11/2026. Antes da carga de
produção, confira com a planilha-mestre do inventário e com a Aegea. Os ativos
com `motivo_da_fila` "pela régua não deveria ser uma ficha" (3 casos) precisam
de decisão: carregar e desativar, ou não carregar. Ver `PENDENCIAS.md`.
