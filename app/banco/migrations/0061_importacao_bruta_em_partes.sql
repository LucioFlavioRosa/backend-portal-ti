-- Importação bruta da varredura (1A): os arquivos da coleta do Databricks, da Azure, do Entra e
-- do Illumio sobem como vieram, em partes de 8 MiB, e são lidos parte a parte. A importação
-- continua no histórico de 0034 (tipo `bruta`); os arquivos e o andamento ficam em
-- `arquivo_da_importacao`; o resultado já casado fica em `resultado_da_importacao` só até
-- aplicar ou por 24 h (decisão do dono de 20/12/2026: aplicar é um clique, sem reenviar). O
-- arquivo nunca fica guardado: só o pedaço da última linha incompleta, enquanto o envio anda.

alter table importacao_da_varredura drop constraint importacao_da_varredura_tipo_check;
alter table importacao_da_varredura
  add constraint importacao_da_varredura_tipo_check
  check (tipo in ('sugestoes', 'detalhes', 'planilha', 'bruta'));

-- `recebendo`: as partes ainda chegam. `falhou`: um arquivo não se leu, ou o envio parou.
alter table importacao_da_varredura drop constraint importacao_da_varredura_situacao_check;
alter table importacao_da_varredura
  add constraint importacao_da_varredura_situacao_check
  check (situacao in ('recebendo', 'simulada', 'aplicada', 'falhou'));

-- A soma dos arquivos de uma pasta passa de 2 GiB, e a das linhas pode passar de 2 bilhões.
alter table importacao_da_varredura alter column tamanho type bigint;
alter table importacao_da_varredura alter column linhas type bigint;

create table arquivo_da_importacao (
  id uuid primary key default gen_random_uuid(),
  importacao_id uuid not null references importacao_da_varredura(id),
  posicao smallint not null check (posicao between 1 and 100),
  nome text not null check (length(nome) between 1 and 255),
  tamanho bigint not null check (tamanho between 1 and 2147483648),
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  tipo text check (length(tipo) between 1 and 60),
  fonte text check (fonte in ('databricks', 'azure', 'entra', 'illumio')),
  coletado_em date,
  situacao text not null check (
    situacao in ('aguardando', 'recebendo', 'lido', 'nao_usado', 'repetido', 'recusado', 'falhou')
  ),
  motivo text check (length(motivo) <= 500),
  repetido_de text check (length(repetido_de) <= 255),
  separador text check (separador in (';', ',')),
  colunas text[] not null default '{}',
  cabecalho_lido boolean not null default false,
  partes smallint not null check (partes between 1 and 256),
  hashes_das_partes text[] not null default '{}',
  linhas bigint not null default 0 check (linhas >= 0),
  contagens jsonb not null default '{}' check (jsonb_typeof(contagens) = 'object'),
  resto bytea not null default ''::bytea check (length(resto) <= 1048576),
  atualizado_em timestamptz not null default now(),
  constraint arquivo_da_importacao_posicao_unica unique (importacao_id, posicao),
  constraint arquivo_da_importacao_partes_recebidas
    check (cardinality(hashes_das_partes) <= partes)
);
-- O mesmo arquivo de uma importação aplicada antes: a tela avisa.
create index arquivo_da_importacao_por_sha256 on arquivo_da_importacao (sha256);

-- Andamento: `update` registra cada parte. Não se apaga: é parte do histórico.
grant select, insert, update on arquivo_da_importacao to painel_app;

create table resultado_da_importacao (
  id uuid primary key default gen_random_uuid(),
  importacao_id uuid not null references importacao_da_varredura(id),
  ativo_id uuid not null references ativo(id),
  grupo text not null check (length(grupo) between 1 and 60),
  chave text not null check (length(chave) between 1 and 500),
  outro_ativo_id uuid references ativo(id),
  fonte text not null check (fonte in ('databricks', 'azure', 'entra', 'illumio')),
  coletado_em date not null,
  contagens jsonb not null default '{}' check (jsonb_typeof(contagens) = 'object'),
  constraint resultado_da_importacao_unico
    unique nulls not distinct (importacao_id, ativo_id, grupo, chave, outro_ativo_id, fonte)
);

-- Área de trabalho, não histórico: apagada ao aplicar ou ao vencer (24 h).
grant select, insert, update, delete on resultado_da_importacao to painel_app;
