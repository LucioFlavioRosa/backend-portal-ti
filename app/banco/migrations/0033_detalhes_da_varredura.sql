-- Detalhes da varredura (D1): a fotografia dos objetos do Databricks de cada ligação do ativo.
-- Só leitura na tela; entra pelo comando `importar_detalhes_da_varredura`. Guarda só a coleta
-- mais recente de cada (ativo, fonte): a nova apaga a anterior e insere, na mesma transação.
-- Não entra em completude, pendência, divergência, selo nem Avaliação.

create table detalhe_da_varredura (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  outro_id uuid references ativo(id),                 -- a outra ponta da ligação
  fonte text not null check (fonte in ('databricks')), -- azure e illumio entram depois, por migration
  coletado_em date not null,
  ligacao text not null check (length(ligacao) between 3 and 200),
  objeto text not null check (objeto in ('catalogo','schema','conexao','pipeline','job','volume','tabela','view')),
  schema_pai text,                                     -- de tabela, view e volume: "bronze.4mdg"
  nome text not null check (length(nome) between 1 and 500),
  ambiente text check (ambiente in ('prd','qas','dev')),
  atualizado_ou_executado_em date,
  execucoes_90d int check (execucoes_90d >= 0),
  ultimo_resultado text,
  acessos_90d int check (acessos_90d >= 0),
  pessoas_90d int check (pessoas_90d >= 0),
  servicos_90d int check (servicos_90d >= 0),
  detalhe text check (length(detalhe) <= 300),
  importado_em timestamptz not null default now(),
  unique (ativo_id, fonte, ligacao, objeto, nome)
);
create index detalhe_da_varredura_ativo on detalhe_da_varredura (ativo_id, fonte, ligacao);
create index detalhe_da_varredura_outro on detalhe_da_varredura (outro_id, fonte);

-- A importação apaga e insere: sem update.
grant select, insert, delete on detalhe_da_varredura to painel_app;
