-- `conceder_acesso` é a única escrita de autorização e nunca deixa o portal sem
-- administrador. Não é fronteira de autorização: quem tem a credencial da aplicação
-- escolhe `quem_concede`; a fronteira é `administrar_acessos`.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'painel_concessao') then
    create role painel_concessao nologin;
  end if;
  -- Quem aplica precisa poder assumir o papel para transferir a posse.
  if not (select rolsuper from pg_roles where rolname = current_user) then
    if current_setting('server_version_num')::int >= 160000 then
      execute format('grant %s to %I with set true', 'painel_concessao', current_user);
    else
      execute format('grant %s to %I', 'painel_concessao', current_user);
    end if;
  end if;
end $$;

grant usage on schema public to painel_concessao;
-- O Postgres exige CREATE do novo dono na transferência; revogado no fim do arquivo.
grant create on schema public to painel_concessao;

grant select on usuario, papel to painel_concessao;
grant update (papel_id, acesso_irrestrito, externo, acesso_expira_em, ativo,
              papel_concedido_por, papel_concedido_em)
  on usuario to painel_concessao;
grant select, insert, delete on usuario_escopo to painel_concessao;

create function chave_do_cadeado_de_administradores()
returns bigint language sql immutable as $$ select 20261106000001::bigint; $$;

create function exigir_administrador_restante()
returns void language plpgsql as $$
begin
  if not exists (
    select 1 from usuario u join papel p on p.id = u.papel_id
     where u.ativo and p.ativo and p.administra_acessos
  ) then
    raise exception
      'Esta operação deixaria o portal sem ninguém que administre acessos. Conceda o papel a outra pessoa antes.';
  end if;
end;
$$;

-- Devolve a primeira torre que não existe. A tabela `torre` nasce na 0007, que
-- redefine esta função; até lá nenhuma torre existe.
create function torre_desconhecida(torres text[])
returns text language sql stable set search_path = public as $$
  select torres[1];
$$;
revoke all on function torre_desconhecida(text[]) from public;
grant execute on function torre_desconhecida(text[]) to painel_concessao;

create function conceder_acesso(
  alvo            uuid,
  quem_concede    uuid,
  codigo_do_papel text,
  irrestrito      boolean,
  eh_externo      boolean,
  expira_em       date,
  torres          text[],
  -- Nulo afirma "vi esta pessoa sem concessão"; não é curinga.
  versao_vista    timestamptz default null
)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  id_do_papel          smallint;
  desconhecida         text;
  versao_atual         timestamptz;
  alvo_administra_hoje boolean := false;
  pode_tirar_admin     boolean := false;
begin
  if quem_concede is null then
    raise exception 'Concessão exige um autor.';
  end if;

  if alvo = quem_concede then
    raise exception 'Ninguém altera o próprio acesso.';
  end if;

  if not exists (
    select 1 from usuario u join papel p on p.id = u.papel_id
     where u.id = quem_concede and u.ativo and p.administra_acessos
  ) then
    raise exception 'Quem concede precisa administrar acessos.';
  end if;

  select coalesce((
    select p.administra_acessos
      from usuario u join papel p on p.id = u.papel_id
     where u.id = alvo and u.ativo and p.ativo
  ), false) into alvo_administra_hoje;

  -- `try`, e antes do `for update`: esperar o cadeado segurando linhas cria deadlock.
  if alvo_administra_hoje then
    if not pg_try_advisory_xact_lock(chave_do_cadeado_de_administradores()) then
      raise exception 'Outra alteração de acesso está em andamento. Tente de novo em instantes.';
    end if;
  end if;

  -- A trava faz a conferência de versão valer sob concorrência.
  select papel_concedido_em into versao_atual from usuario where id = alvo for update;
  if not found then
    raise exception 'Usuário não encontrado.';
  end if;

  if versao_atual is distinct from versao_vista then
    raise exception 'O acesso desta pessoa mudou enquanto o formulário estava aberto. Recarregue e refaça.';
  end if;

  if codigo_do_papel is null then
    -- Revogar limpa tudo: o alcance antigo não volta com um papel novo.
    id_do_papel := null;
    irrestrito  := false;
    eh_externo  := false;
    expira_em   := null;
    torres      := '{}';
  else
    select id into id_do_papel from papel where codigo = codigo_do_papel and ativo;
    if id_do_papel is null then
      raise exception 'Papel desconhecido ou inativo: %', codigo_do_papel;
    end if;

    if eh_externo and expira_em is null then
      raise exception 'Acesso externo exige prazo.';
    end if;

    if irrestrito and eh_externo then
      raise exception 'Acesso irrestrito não se combina com acesso externo.';
    end if;

    if not irrestrito and cardinality(coalesce(torres, '{}')) > 0 then
      desconhecida := torre_desconhecida(torres);
      if desconhecida is not null then
        raise exception 'Torre desconhecida: %', desconhecida;
      end if;
    end if;
  end if;

  pode_tirar_admin := alvo_administra_hoje and not coalesce(
    (select p.administra_acessos from papel p where p.id = id_do_papel), false
  );

  -- Local à transação: é o autor que os gatilhos de auditoria leem.
  perform set_config('painel.usuario_id', quem_concede::text, true);

  update usuario
     set papel_id            = id_do_papel,
         acesso_irrestrito   = irrestrito,
         externo             = eh_externo,
         acesso_expira_em    = expira_em,
         papel_concedido_por = quem_concede,
         -- `clock_timestamp`: duas concessões na mesma transação precisam mudar a versão.
         papel_concedido_em  = clock_timestamp()
   where id = alvo;

  delete from usuario_escopo where usuario_id = alvo;

  if id_do_papel is not null and not irrestrito then
    insert into usuario_escopo (usuario_id, dimensao, valor)
    select alvo, 'torre', unnest(coalesce(torres, '{}'));
  end if;

  if pode_tirar_admin then
    perform exigir_administrador_restante();
  end if;
end;
$$;

alter function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  owner to painel_concessao;
revoke all on function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  from public;
grant execute on function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  to painel_app;
grant execute on function chave_do_cadeado_de_administradores() to painel_app, painel_concessao;
grant execute on function exigir_administrador_restante() to painel_app, painel_concessao;

revoke create on schema public from painel_concessao;
