-- O histórico da ficha. A trilha é por gatilho, para registrar a mudança venha de onde vier;
-- os fatos de domínio, em frase de gente, entram em `ativo_evento`.
-- `usuario_id` vem de `painel.usuario_id`, declarado pela aplicação; `origem` é `session_user`,
-- que quem escreve não escolhe. Autor nulo com origem preenchida é alteração fora da aplicação.

create table ativo_auditoria (
  id bigserial primary key,
  ativo_id uuid not null,
  tabela text not null,
  campo text not null,
  valor_anterior text,
  valor_novo text,
  usuario_id uuid,
  origem text,
  ocorrido_em timestamptz not null default now()
);
create index ativo_auditoria_ativo on ativo_auditoria (ativo_id, ocorrido_em desc);

create table ativo_evento (
  id bigserial primary key,
  ativo_id uuid not null references ativo(id),
  tipo text not null,
  texto text not null,
  dados jsonb not null default '{}',
  por uuid references usuario(id),
  ocorrido_em timestamptz not null default now()
);
comment on column ativo_evento.texto is 'Frase de gente, sem HTML: quem estiliza é o front.';
create index ativo_evento_ativo on ativo_evento (ativo_id, ocorrido_em desc);

-- A aplicação lê a trilha e não escreve nela; do evento, só acrescenta.
grant select on ativo_auditoria to painel_app;
grant select, insert on ativo_evento to painel_app;
grant usage, select on sequence ativo_evento_id_seq to painel_app;

grant insert on ativo_auditoria to painel_auditoria;
grant usage, select on sequence ativo_auditoria_id_seq to painel_auditoria;

-- O Postgres exige CREATE do novo dono na transferência; revogado no fim do arquivo.
grant create on schema public to painel_auditoria;

create or replace function registrar_alteracao()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  -- Mudam a cada gravação, ou repetem outra coluna: só fariam ruído no histórico.
  ignoradas constant text[] := array['versao', 'atualizado_em', 'nome_normalizado'];
  linha    jsonb := to_jsonb(coalesce(new, old));
  anterior jsonb := to_jsonb(old);
  novo     jsonb := to_jsonb(new);
  alvo     uuid  := coalesce(linha ->> 'ativo_id', linha ->> 'id')::uuid;
  nome     text;
  autor    uuid;
begin
  begin
    autor := nullif(current_setting('painel.usuario_id', true), '')::uuid;
  exception when others then
    autor := null;
  end;

  if tg_op = 'UPDATE' then
    for nome in select jsonb_object_keys(novo) loop
      if nome <> all (ignoradas) and (anterior ->> nome) is distinct from (novo ->> nome) then
        insert into ativo_auditoria
          (ativo_id, tabela, campo, valor_anterior, valor_novo, usuario_id, origem)
        values (alvo, tg_table_name, nome, anterior ->> nome, novo ->> nome, autor, session_user);
      end if;
    end loop;
  else
    insert into ativo_auditoria
      (ativo_id, tabela, campo, valor_anterior, valor_novo, usuario_id, origem)
    values (
      alvo,
      tg_table_name,
      lower(tg_op),
      case when tg_op = 'DELETE' then (anterior - 'ativo_id')::text end,
      case when tg_op = 'INSERT' then (novo - 'ativo_id')::text end,
      autor,
      session_user
    );
  end if;

  return coalesce(new, old);
end;
$$;

alter function registrar_alteracao() owner to painel_auditoria;

create trigger auditar_ativo
  after insert or update or delete on ativo
  for each row execute function registrar_alteracao();
create trigger auditar_ativo_area
  after insert or update or delete on ativo_area
  for each row execute function registrar_alteracao();
create trigger auditar_ativo_hospedagem
  after insert or update or delete on ativo_hospedagem
  for each row execute function registrar_alteracao();
create trigger auditar_ativo_funcao
  after insert or update or delete on ativo_funcao
  for each row execute function registrar_alteracao();
create trigger auditar_triagem
  after insert or update or delete on triagem
  for each row execute function registrar_alteracao();

revoke create on schema public from painel_auditoria;
