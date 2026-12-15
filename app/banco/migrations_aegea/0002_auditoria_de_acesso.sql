-- Trilha da autorização por gatilho: registra a mudança venha de onde vier.
--
-- `concedido_por` vem de `painel.usuario_id`, declarado pela aplicação; `origem` é
-- `session_user`, que quem escreve não escolhe. Autor nulo com origem preenchida é
-- alteração feita fora da aplicação.

-- `security definer` com `search_path = public` só é seguro se ninguém criar objeto ali.
revoke create on schema public from public;

-- `revoke` em schema alheio só avisa; por isso confere (Postgres 15 ou mais novo).
do $$
begin
  if has_schema_privilege('public', 'public', 'CREATE') then
    raise exception
      'PUBLIC ainda pode criar objeto no schema public. Use Postgres 15+, ou aplique como dono do schema.';
  end if;
end $$;

create table usuario_auditoria (
  id             bigserial   primary key,
  usuario_id     uuid        not null references usuario(id),
  concedido_por  uuid        references usuario(id),
  -- Identifica a transação, não o evento: para reconstruir uma edição, ordene por `id`.
  ocorrido_em    timestamptz not null default now(),
  campo          text        not null,
  valor_anterior text,
  valor_novo     text,
  origem         text
);
create index idx_usuario_auditoria_alvo on usuario_auditoria (usuario_id, ocorrido_em desc);
create index idx_usuario_auditoria_autor on usuario_auditoria (concedido_por, ocorrido_em desc);

create or replace function registrar_mudanca_de_acesso()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  -- Só o que decide o que a pessoa alcança.
  vigiadas constant text[] := array[
    'papel_id', 'acesso_irrestrito', 'externo', 'acesso_expira_em', 'ativo'
  ];
  anterior jsonb := to_jsonb(old);
  novo     jsonb := to_jsonb(new);
  nome     text;
  de       text;
  para     text;
  autor    uuid;
begin
  begin
    autor := nullif(current_setting('painel.usuario_id', true), '')::uuid;
  exception when others then
    autor := null;
  end;

  foreach nome in array vigiadas loop
    de   := anterior ->> nome;
    para := novo ->> nome;
    if de is distinct from para then
      insert into usuario_auditoria
        (usuario_id, concedido_por, campo, valor_anterior, valor_novo, origem)
      values (new.id, autor, nome, de, para, session_user);
    end if;
  end loop;

  return new;
end;
$$;

create trigger auditar_acesso_do_usuario
  after update on usuario
  for each row execute function registrar_mudanca_de_acesso();

create or replace function registrar_mudanca_de_escopo()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  linha jsonb := to_jsonb(coalesce(new, old));
  autor uuid;
begin
  begin
    autor := nullif(current_setting('painel.usuario_id', true), '')::uuid;
  exception when others then
    autor := null;
  end;

  insert into usuario_auditoria
    (usuario_id, concedido_por, campo, valor_anterior, valor_novo, origem)
  values (
    (linha ->> 'usuario_id')::uuid,
    autor,
    'escopo.' || (linha ->> 'dimensao'),
    case when tg_op in ('DELETE', 'UPDATE') then to_jsonb(old) ->> 'valor' end,
    case when tg_op in ('INSERT', 'UPDATE') then to_jsonb(new) ->> 'valor' end,
    session_user
  );

  return coalesce(new, old);
end;
$$;

create trigger auditar_escopo
  after insert or update or delete on usuario_escopo
  for each row execute function registrar_mudanca_de_escopo();

