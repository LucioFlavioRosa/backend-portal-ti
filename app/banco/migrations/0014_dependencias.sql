-- O grafo. `dependencia` e `ativo_impacto_funcao` nascem vazias; `provedor_por_resposta` é estrutura.

create table dependencia (
  id uuid primary key default gen_random_uuid(),
  origem_id uuid not null references ativo(id),
  destino_id uuid references ativo(id),
  destino_externo text,
  sentido_externo text check (sentido_externo in ('recebe', 'envia')),
  tipo text not null check (tipo in ('dados', 'infra', 'para')),
  grau text check (grau in ('para', 'degrada')),
  fluxo text check (fluxo in ('negocio', 'identidade', 'logs', 'arquivos')),
  meio text,
  frequencia text,
  mantido_por text,
  situacao text not null default 'ativa' check (situacao in ('ativa', 'planejada')),
  observacao text,
  fonte text not null,
  declarada_no_ativo uuid not null references ativo(id),
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  constraint um_destino check ((destino_id is null) <> (destino_externo is null)),
  constraint sem_laco check (destino_id is null or destino_id <> origem_id),
  constraint grau_so_em_para check (grau is null or tipo = 'para'),
  constraint sentido_so_em_externo check (sentido_externo is null or destino_externo is not null)
);
comment on column dependencia.origem_id is 'Em `infra`, é o provedor: se ela parar, o destino para.';
comment on column dependencia.sentido_externo is 'Só em sistema fora do inventário: o ativo recebe dele ou envia para ele.';
comment on column dependencia.fonte is 'ficha:d1, ficha:d2, ficha:d3, resposta:a3, resposta:s4 ou carga.';
create unique index dependencia_unica
  on dependencia (origem_id, coalesce(destino_id::text, destino_externo), tipo, coalesce(sentido_externo, ''));
create index dependencia_destino on dependencia (destino_id);
create index dependencia_declarada on dependencia (declarada_no_ativo);

create table ativo_impacto_funcao (
  ativo_id uuid not null references ativo(id),
  funcao_id text not null references funcao(id),
  grau text not null check (grau in ('para', 'degrada')),
  primary key (ativo_id, funcao_id)
);
create index ativo_impacto_funcao_funcao on ativo_impacto_funcao (funcao_id);

create table provedor_por_resposta (
  pergunta_id text not null,
  valor text not null,
  provedor_codigo text not null,
  observacao text not null,
  primary key (pergunta_id, valor)
);
comment on table provedor_por_resposta is 'Sem FK em `provedor_codigo`: o ativo pode ainda não ter sido registrado, e aí não há ligação.';
insert into provedor_por_resposta (pergunta_id, valor, provedor_codigo, observacao) values
  ('a3', 'Power Automate', 'microsoft-power-platform', 'ferramenta'),
  ('s4', 'SSO pelo Microsoft Entra ID', 'microsoft-entraid', 'login (Camada 5)'),
  ('s4', 'Active Directory (LDAP / Kerberos)', 'active-directory', 'login (Camada 5)');

grant select, insert, update, delete on dependencia, ativo_impacto_funcao to painel_app;
grant select on provedor_por_resposta to painel_app;

-- O Postgres exige CREATE do novo dono na transferência; revogado no fim do arquivo.
grant create on schema public to painel_auditoria;

-- `dependencia` não tem `ativo_id`: o histórico fica na ficha que declarou a ligação.
create or replace function registrar_alteracao_de_dependencia()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  ignoradas constant text[] := array['id', 'criado_por', 'criado_em'];
  linha    jsonb := to_jsonb(coalesce(new, old));
  anterior text := (to_jsonb(old) - ignoradas)::text;
  novo     text := (to_jsonb(new) - ignoradas)::text;
  autor    uuid;
begin
  if anterior is not distinct from novo then
    return coalesce(new, old);
  end if;

  begin
    autor := nullif(current_setting('painel.usuario_id', true), '')::uuid;
  exception when others then
    autor := null;
  end;

  insert into ativo_auditoria
    (ativo_id, tabela, campo, valor_anterior, valor_novo, usuario_id, origem)
  values (
    (linha ->> 'declarada_no_ativo')::uuid,
    tg_table_name,
    linha ->> 'tipo',
    anterior,
    novo,
    autor,
    session_user
  );
  return coalesce(new, old);
end;
$$;

alter function registrar_alteracao_de_dependencia() owner to painel_auditoria;

create trigger auditar_dependencia
  after insert or update or delete on dependencia
  for each row execute function registrar_alteracao_de_dependencia();
create trigger auditar_ativo_impacto_funcao
  after insert or update or delete on ativo_impacto_funcao
  for each row execute function registrar_alteracao();

revoke create on schema public from painel_auditoria;
