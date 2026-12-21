-- Varreduras brutas, etapa 3 (Azure e Entra ID).
--
-- 1. O login do ativo pelo Entra ID: só contagens e a data do último login, uma linha por
--    (ativo, fonte). A coleta mais nova substitui a anterior; a anterior fica no histórico
--    (`ativo_auditoria`, pelo gatilho). Nenhum nome de pessoa, e-mail, IP ou nome de aplicativo.
--    "Pessoas distintas" não vem nos arquivos de hoje: a coluna existe e fica nula (decisão Q4).
-- 2. Os detalhes da varredura aceitam a Azure: os recursos de cada ativo, agrupados pelo grupo
--    de recursos (que ocupa a `ligacao`). Os tipos de objeto valem por fonte.

create table login_do_ativo (
  ativo_id uuid not null references ativo(id),
  fonte text not null check (fonte in ('entra')),
  periodo_dias int check (periodo_dias between 1 and 366),
  sucesso int check (sucesso >= 0),
  falha int check (falha >= 0),
  ultimo_login date,
  -- Sem fonte hoje (Q4): fica nula até uma migration abrir a coluna.
  pessoas_distintas int check (pessoas_distintas is null),
  coletado_em date not null,
  importacao_id uuid references importacao_da_varredura(id),
  atualizado_em timestamptz not null default now(),
  primary key (ativo_id, fonte),
  constraint login_com_alguma_contagem
    check (sucesso is not null or falha is not null or ultimo_login is not null)
);

-- A coleta se substitui; não se apaga.
grant select, insert, update on login_do_ativo to painel_app;

create trigger auditar_login_do_ativo
  after insert or update or delete on login_do_ativo
  for each row execute function registrar_alteracao();

alter table detalhe_da_varredura drop constraint detalhe_da_varredura_fonte_check;
alter table detalhe_da_varredura add constraint detalhe_da_varredura_fonte_check
  check (fonte in ('databricks', 'azure'));

alter table detalhe_da_varredura drop constraint detalhe_da_varredura_objeto_check;
alter table detalhe_da_varredura add constraint detalhe_da_varredura_objeto_check
  check (
    (fonte = 'databricks'
      and objeto in ('catalogo','schema','conexao','pipeline','job','volume','tabela','view'))
    or (fonte = 'azure'
      and objeto in ('web_app','vm','banco','aks','storage','recurso'))
  );
