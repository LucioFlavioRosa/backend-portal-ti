-- O perfil pelo grupo do Entra ID (PERFIS-E-PERMISSOES.md §8, P113).
--
-- Com `PERFIS_PELO_ENTRA` ligado, a aplicação decide o perfil pelos grupos da conta e o
-- aplica por esta função, a cada login e a cada releitura (5 minutos). Cria a coluna
-- `convidado` e as funções. Como `conceder_acesso`, não é fronteira de autorização; é
-- integridade e trilha:
--   * só os perfis dos grupos (superusuario, owner, comum) ou nenhum;
--   * o cadeado dos administradores é esperado, não recusado, e vem ANTES de ler a conta;
--     a conta é lida com `for update` e a decisão é tomada sobre a linha travada;
--   * nunca deixa o portal sem superusuário em vigor (ativo, perfil ativo, prazo não
--     vencido): mantém o perfil e grava uma linha `perfil_do_grupo_retido`, uma por episódio;
--   * a troca de perfil e de `externo` fica na trilha pelo gatilho da 0002, sem autor;
--   * não toca em conta desativada nem no perfil dado à mão ao externo que não segue o grupo.
-- Quem chama não pode segurar a linha da conta antes: esperar o cadeado com a linha presa
-- cria deadlock com `conceder_acesso`, que pega o cadeado e depois a linha.
--
-- A marca de convidado B2B do token fica em `convidado`, e não em `externo`: `externo` é o
-- acesso dado à mão, com prazo (`externo_tem_prazo`, 0001), e `conceder_acesso` o desliga
-- ao revogar. Só o login a escreve, por esta função; a aplicação não tem `update` nela.

alter table usuario add column if not exists convidado boolean not null default false;
grant update (convidado) on usuario to painel_concessao;

-- O gatilho da 0002 passa a vigiar também `convidado`, com `pg_temp` no fim do caminho.
-- Igual ao da 0002 no resto.
create or replace function registrar_mudanca_de_acesso()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  -- Só o que decide o que a pessoa alcança.
  vigiadas constant text[] := array[
    'papel_id', 'acesso_irrestrito', 'externo', 'acesso_expira_em', 'ativo', 'convidado'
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

alter function registrar_mudanca_de_acesso() owner to painel_auditoria;

grant create on schema public to painel_concessao;

-- A linha de "perfil mantido" não é mudança de coluna, e o gatilho da 0002 não a grava:
-- quem a grava é `reter_ultimo_superusuario`, como dona. Só `select` (para não repetir a
-- linha) e `insert`: a trilha não se altera nem se apaga.
grant select, insert on usuario_auditoria to painel_concessao;
grant usage on sequence usuario_auditoria_id_seq to painel_concessao;

create or replace function reter_ultimo_superusuario(alvo uuid, de text, para text)
returns void
language sql
set search_path = public, pg_temp
as $$
  insert into usuario_auditoria
    (usuario_id, concedido_por, campo, valor_anterior, valor_novo, origem)
  select alvo, null, 'perfil_do_grupo_retido', de, para, session_user
   where (select a.campo from usuario_auditoria a
           where a.usuario_id = alvo order by a.id desc limit 1)
         is distinct from 'perfil_do_grupo_retido';
$$;

alter function reter_ultimo_superusuario(uuid, text, text) owner to painel_concessao;
revoke all on function reter_ultimo_superusuario(uuid, text, text) from public;

-- Superusuário em vigor: conta ativa, perfil ativo que administra acessos, prazo não vencido.
create or replace function administra_em_vigor(conta uuid)
returns boolean
language sql
stable
set search_path = public, pg_temp
as $$
  select exists (
    select 1 from usuario u join papel p on p.id = u.papel_id
     where u.id = conta and u.ativo and p.ativo and p.administra_acessos
       and coalesce(u.acesso_expira_em >= current_date, true)
  );
$$;

alter function administra_em_vigor(uuid) owner to painel_concessao;
revoke all on function administra_em_vigor(uuid) from public;

create or replace function aplicar_perfil_do_grupo(
  alvo             uuid,
  codigo           text,
  -- Falso para o convidado de domínio que não é parceiro: o grupo só pode tirar o que deu.
  segue_o_grupo    boolean,
  -- A marca de convidado do token, no login; nula na releitura (fica a gravada).
  convidado_do_token boolean
)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_novo         smallint;
  novo_administra boolean;
  conta           record;
  mudou           boolean := false;
begin
  -- Quem não segue o grupo nunca recebe perfil dele: o pedido vira "sem perfil".
  select max(p.id), coalesce(bool_or(p.administra_acessos), false) into id_novo, novo_administra
    from papel p
   where (p.codigo, p.ativo, segue_o_grupo, p.codigo in ('superusuario', 'owner', 'comum'))
       = (aplicar_perfil_do_grupo.codigo, true, true, true);
  -- Com código nulo, os dois são nulos e passa.
  if segue_o_grupo and (id_novo is null) <> (codigo is null) then
    raise exception 'Perfil fora dos grupos do Entra ou inativo: %', codigo;
  end if;

  perform pg_advisory_xact_lock(chave_do_cadeado_de_administradores());
  -- `do_grupo`: sem autor de concessão, sem prazo e sem a marca de acesso externo.
  select u.papel_id, p.codigo,
         num_nonnulls(u.papel_concedido_por, u.acesso_expira_em, nullif(u.externo, false)) = 0
           as do_grupo
    into conta
    from usuario u left join papel p on p.id = u.papel_id
   where (u.id, u.ativo) = (alvo, true)
     for update of u;
  if not found then
    return false;
  end if;

  -- A mudança vem do Entra, não de uma pessoa: a trilha fica sem autor.
  perform set_config('painel.usuario_id', '', true);

  -- Nula (releitura), a comparação é nula e a linha fica.
  update usuario set convidado = convidado_do_token
   where id = alvo and convidado <> convidado_do_token;
  mudou := found;

  -- Fica como está: o mesmo perfil que já veio do grupo, ou o dado à mão a quem não segue.
  if conta.papel_id is not distinct from id_novo and conta.do_grupo
     or not (segue_o_grupo or conta.do_grupo) then
    return mudou;
  end if;

  if administra_em_vigor(alvo) and not novo_administra and not exists (
       select 1 from usuario u where u.id <> alvo and administra_em_vigor(u.id)
     ) then
    perform reter_ultimo_superusuario(alvo, conta.codigo, codigo);
    return mudou;
  end if;

  -- Quem segue o grupo perde a concessão à mão: autor, acesso externo e prazo.
  update usuario
     set papel_id            = id_novo,
         acesso_irrestrito   = id_novo is not null,
         papel_concedido_por = null,
         papel_concedido_em  = clock_timestamp(),
         externo             = false,
         acesso_expira_em    = null
   where id = alvo;
  return true;
end;
$$;

alter function aplicar_perfil_do_grupo(uuid, text, boolean, boolean) owner to painel_concessao;
revoke all on function aplicar_perfil_do_grupo(uuid, text, boolean, boolean) from public;
grant execute on function aplicar_perfil_do_grupo(uuid, text, boolean, boolean) to painel_app;

revoke create on schema public from painel_concessao;
