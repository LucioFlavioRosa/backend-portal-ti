# 4. Modelo de dados

O DDL está em `banco/schema.sql`, as visões em `banco/visoes.sql` e as consultas das telas em `banco/consultas.sql`. Este documento explica o desenho. O schema se chama `inv_ia` no pacote; use o nome e o mecanismo de migrations do portal.

## Visão de conjunto

```
importacao (1 por arquivo enviado; no máximo 1 ativa por tipo)
   │ importacao_id
   ├── agente_inventario                 ← inventario_agentes
   ├── agente_declarativo_uso            ← declarativos_agentes
   ├── usuario_declarativo_uso           ← declarativos_usuarios
   ├── usuario_agente_declarativo_uso    ← declarativos_usuarios_agentes
   ├── usuario_ativo                     ← usuarios_ativos
   ├── consumo_ambiente_dia              ← consumo_ambiente
   ├── consumo_agente                    ← consumo_agente
   ├── consumo_usuario                   ← consumo_usuario
   └── classificacao_agente              ← classificacao_base360

agente_governanca, agente_evento         ← criados no portal; não dependem de importação

vw_inventario_atual, vw_consumo_item, vw_item   ← leitura das telas (só importações ativas)
```

## Importações

`importacao` guarda um registro por arquivo enviado: tipo, nome original, caminho no blob, hash, data de referência, período encontrado no conteúdo, estado, motivo de rejeição, contagens, avisos e erros. O tipo é nulo até a detecção e continua nulo quando o arquivo não é reconhecido; uma restrição impede que uma importação sem tipo avance além da validação, e outra impede que uma importação não concluída fique ativa.

- **`ativa`**: um índice único parcial garante no máximo uma importação ativa por tipo de arquivo. As telas leem só as ativas.
- **Troca atômica**: as linhas de uma importação são gravadas com `ativa = false`. Ao concluir, na mesma transação, a ativa anterior do mesmo tipo é desativada e a nova é ativada. Quem lê nunca vê dados pela metade.
- **Histórico**: importações anteriores ficam no banco e podem ser reativadas. A política de retenção (pendência P3) define quantas manter; apagar uma importação apaga suas linhas em cascata.
- **Reenvio**: o hash SHA-256 identifica o mesmo arquivo enviado de novo.

Os estados e as transições estão em `06-upload-e-importacao.md`.

## Tabelas de carga

Uma tabela por tipo de arquivo, com as colunas descritas em `03-arquivos-de-entrada.md`. Pontos de atenção:

- `agente_inventario`: chave `(importacao_id, title_id)`. Guarda listas em `text[]` (canais, itens de SharePoint, arquivos) e ações em `jsonb`.
- `consumo_agente`, `consumo_usuario`, `consumo_ambiente_dia`: não têm chave natural; usam identidade. O mesmo agente ocupa várias linhas.
- `classificacao_agente`: chave `(importacao_id, agent_id_canonico)`; liga ao inventário por `title_id` e, quando o agente não está no inventário, ao consumo por `agent_id_consumo`.

Uma forma direta de carregar em lote no Postgres é enviar as linhas como JSON e usar `jsonb_populate_recordset`, que respeita vetores e `jsonb`:

```sql
insert into inv_ia.agente_inventario (importacao_id, title_id, nome, /* ... */ canais)
select importacao_id, title_id, nome, /* ... */ canais
from jsonb_populate_recordset(null::inv_ia.agente_inventario, $1::jsonb);
```

Use essa forma só se combinar com o acesso a banco do portal; `COPY` ou inserção em lote pelo ORM servem igualmente.

## Como os arquivos se ligam

| De | Para | Chave | Cobertura no export real |
|---|---|---|---|
| `agente_declarativo_uso.agent_id` | `agente_inventario.title_id` | Texto igual | 292 de 298 |
| `consumo_agente.agent_id` | `agente_inventario.bot_id` | GUID em minúsculas | 65 dos 151 identificadores de consumo |
| `consumo_agente` | `agente_inventario` | `agent_id = bot_id` **e** `environment_id` igual | O mesmo bot existe em mais de um ambiente |
| `consumo_usuario.agent_id` | `consumo_agente.agent_id` | GUID em minúsculas | 150 de 151 |
| `classificacao_agente.title_id` | `agente_inventario.title_id` | Texto igual | 2.997 de 2.997 |
| `usuario_ativo.upn`, `owner_upn`, `user_email` | entre si | E-mail em minúsculas | — |

Dois cuidados com o consumo:

1. **Créditos por agente e ambiente.** No inventário, 38 `bot_id` se repetem, porque o mesmo bot aparece em ambientes diferentes (desenvolvimento, homologação, produção). Por isso os créditos são atribuídos ao par `bot_id` + `environment_id`. Nos dados reais nenhum crédito ficou sem par.
2. **Totais vêm das tabelas de consumo.** Quatro pares `bot_id` + `environment_id` estão duplicados no inventário. Hoje eles não têm consumo, mas, para não contar em dobro no futuro, indicadores de total de créditos devem somar `consumo_agente`, não `vw_item`.

## `vw_item`: a lista do inventário

É a união de três conjuntos, com as mesmas colunas:

1. **Agentes do inventário** (`origem` = `tenant` ou `catalogo`), com créditos, classificação e governança.
2. **Itens só do consumo** (`origem` = `fora_inventario`): identificadores dos relatórios de consumo que não batem com nenhum `bot_id`. São `Fluxo` quando o produto é Power Automate e `Agente` nos demais casos. Chave: `'C_' || agent_id`.
3. **Agentes declarativos fora do inventário** (`origem` = `fora_inventario`): identificadores do relatório de uso que não batem com nenhum `title_id`. Chave: o próprio identificador.

Colunas principais:

| Coluna | Significado |
|---|---|
| `chave_item` | Identificador estável do item nas telas e na API |
| `tipo`, `origem`, `plataforma`, `status` | Classificação básica; `plataforma` é `Catálogo` quando o arquivo traz vazio |
| `responsavel_email`, `responsavel_origem`, `empresa`, `tem_dono` | Responsável atribuído no portal ou, na falta, o dono do arquivo; a origem é `portal`, `inventario` ou `consumo`; empresa é o domínio do e-mail |
| `criado_em`, `modificado_em`, `ultimo_uso`, `dias_sem_uso` | Datas; `dias_sem_uso` conta a partir da data de referência |
| `usuarios_ativos`, `total_sessoes` | Uso em cerca de 30 dias |
| `creditos_faturados`, `creditos_nao_faturados` | Consumo em 180 dias do par agente + ambiente |
| `categoria`, `eixo_valor`, `confianca_categoria`, `recorte` | Classificação e recorte |
| capacidades | `le_sharepoint_onedrive`, `qtd_itens_sharepoint`, `usa_code_interpreter`, `gera_imagens`, `tem_arquivos`, `qtd_arquivos`, `tem_custom_actions`, `custom_actions` |
| `al_*` | Um booleano por alerta |
| `la_*` | Um booleano por lacuna que não é alerta |
| `data_ref` | Data de referência do inventário ativo |

As regras de cada coluna calculada estão em `05-regras-de-negocio.md`.

Se a visão ficar lenta com volumes maiores, materialize-a e atualize ao fim de cada importação. Com os volumes atuais (cerca de 3 mil itens) não é necessário.

## Governança

- `agente_governanca`: uma linha por item que recebeu ação. Guarda o responsável atribuído no portal (que passa a valer no lugar do dono do arquivo) e a marcação para desativação.
- `agente_evento`: histórico de ações, com tipo, descrição, autor e data.

A chave é `chave_item`. Como o `title_id` é estável entre exports, o que foi registrado continua valendo depois de uma nova importação. Se um agente sair do inventário, sua linha de governança fica órfã e simplesmente deixa de aparecer.

## Dados pessoais nas tabelas

| Tabela | Colunas |
|---|---|
| `agente_inventario` | `owner_upn`, `creator_upn`, `instrucoes` (conteúdo sensível), `itens_sharepoint_onedrive` (URLs podem conter nome de pessoa) |
| `usuario_declarativo_uso`, `usuario_agente_declarativo_uso`, `usuario_ativo` | `upn`, `nome_exibicao` |
| `consumo_usuario` | `user_email`, `user_id` |
| `consumo_ambiente_dia`, `consumo_agente` | `environment_nome` (ambientes pessoais levam o nome do desenvolvedor) |
| `agente_governanca`, `agente_evento` | e-mails de responsável e de autor |
| `importacao` | `enviado_por` |
