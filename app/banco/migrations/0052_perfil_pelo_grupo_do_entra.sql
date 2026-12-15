-- O perfil pelo grupo do Entra ID (PERFIS-E-PERMISSOES.md §8, P113).
--
-- Com `PERFIS_PELO_ENTRA` ligado, a aplicação decide o perfil pelos grupos da conta e o
-- aplica por esta função, a cada login e a cada releitura (5 minutos). Cria a coluna
-- `convidado` e as funções. Como `conceder_acesso`, não é fronteira de autorização; é
-- integridade e trilha:
--   * só os perfis dos grupos (superusuario, owner, comum) ou nenhum;
--   * o cadeado dos administradores é esperado, não recusado, e vem ANTES de ler a conta;
--     a conta é lida com `for update`, e a decisão tomada sobre outra conta (convidado ou
--     e-mail diferentes do que quem decidiu viu) não se aplica: volta `obsoleta`;
--   * nunca deixa o portal sem superusuário em vigor (ativo, perfil ativo, prazo não
--     vencido): mantém o perfil e grava uma linha `perfil_do_grupo_retido` por episódio;
--   * a troca de perfil, de `externo` e de `convidado` fica na trilha pelo gatilho, sem autor;
--   * não toca em conta desativada; de quem não segue o grupo, só fica o acesso externo
--     dado à mão com prazo.
-- Quem chama não pode segurar a linha da conta antes: esperar o cadeado com a linha presa
-- cria deadlock com `conceder_acesso`, que pega o cadeado e depois a linha.
--
-- A marca de convidado B2B fica em `convidado`, e não em `externo`: `externo` é o acesso
-- dado à mão, com prazo (`externo_tem_prazo`, 0001), e `conceder_acesso` o desliga ao
-- revogar. Nula é "ainda não classificada": o grupo não dá nem tira nada dela até o
-- próximo login. Só o login a escreve, por esta função; a aplicação não a insere nem a muda.

alter table usuario add column if not exists convidado boolean;
grant update (convidado) on usuario to painel_concessao;

-- A aplicação cria a conta sem a marca: insere todas as colunas, menos `convidado`.
revoke insert on usuario from painel_app;
grant insert (
  id, entra_object_id, email, nome, ativo, provisionado_em, ultimo_acesso_em, papel_id,
  acesso_irrestrito, externo, acesso_expira_em, papel_concedido_por, papel_concedido_em,
  sessoes_validas_desde
) on usuario to painel_app;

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

-- Classificação das contas que já existem, só com o que o banco sabe: quem tem acesso
-- externo dado à mão, ou `#EXT#` no e-mail, é convidado. Os domínios da casa são
-- configuração, e não estão aqui: o resto fica nulo até o próximo login.
update usuario set convidado = true where externo or email ilike '%#ext#%';

grant create on schema public to painel_concessao;

-- A linha de "perfil mantido" não é mudança de coluna, e o gatilho não a grava: quem a
-- grava é `reter_ultimo_superusuario`, como dona. Só `select` (para não repetir a linha no
-- mesmo episódio) e `insert`: a trilha não se altera nem se apaga.
grant select, insert on usuario_auditoria to painel_concessao;
grant usage on sequence usuario_auditoria_id_seq to painel_concessao;

-- Uma linha por episódio: não repete enquanto o perfil não mudar desde a última retenção.
create or replace function reter_ultimo_superusuario(alvo uuid, de text, para text)
returns void
language sql
set search_path = public, pg_temp
as $$
  insert into usuario_auditoria
    (usuario_id, concedido_por, campo, valor_anterior, valor_novo, origem)
  select alvo, null, 'perfil_do_grupo_retido', de, para, session_user
   where not exists (
     select 1 from usuario_auditoria a
      where a.usuario_id = alvo and a.campo = 'perfil_do_grupo_retido'
        and a.id > coalesce((select max(b.id) from usuario_auditoria b
                              where b.usuario_id = alvo and b.campo = 'papel_id'), 0)
   );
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
     where (u.id, u.ativo, p.ativo, p.administra_acessos,
            coalesce(u.acesso_expira_em >= current_date, true))
         = (conta, true, true, true, true)
  );
$$;

alter function administra_em_vigor(uuid) owner to painel_concessao;
revoke all on function administra_em_vigor(uuid) from public;

-- Devolve `mudou`, `igual`, `retido` (último superusuário), `obsoleta` (a conta mudou
-- depois da decisão) ou `ausente` (sem conta ativa).
create or replace function aplicar_perfil_do_grupo(
  alvo               uuid,
  codigo             text,
  -- Falso para o convidado de domínio que não é parceiro. Nulo: a Graph não deu os grupos,
  -- e só a marca de convidado do login é gravada.
  segue_o_grupo      boolean,
  -- A marca do token, no login; nula na releitura (fica a gravada).
  convidado_do_token boolean,
  -- O que a releitura viu ao decidir; nulos no login, que decide pelo token.
  convidado_visto    boolean,
  email_visto        text
)
returns text
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_novo         smallint;
  novo_administra boolean;
  conta           record;
  resultado       text := 'igual';
begin
  -- Quem não segue o grupo nunca recebe perfil dele: o pedido vira "sem perfil".
  select max(p.id), coalesce(bool_or(p.administra_acessos), false) into id_novo, novo_administra
    from papel p
   where (p.codigo, p.ativo, segue_o_grupo, p.codigo in ('superusuario', 'owner', 'comum'))
       = (aplicar_perfil_do_grupo.codigo, true, true, true);
  if (segue_o_grupo, (id_novo is null) <> (codigo is null)) = (true, true) then
    raise exception 'Perfil fora dos grupos do Entra ou inativo: %', codigo;
  end if;

  perform pg_advisory_xact_lock(chave_do_cadeado_de_administradores());
  -- `do_grupo`: sem autor, sem prazo e sem acesso externo. `com_prazo`: dado à mão, com prazo.
  select u.papel_id, u.convidado, u.email, p.codigo,
         num_nonnulls(u.papel_concedido_por, u.acesso_expira_em, nullif(u.externo, false)) = 0
           as do_grupo,
         num_nonnulls(u.papel_concedido_por, u.acesso_expira_em) = 2 as com_prazo
    into conta
    from usuario u left join papel p on p.id = u.papel_id
   where (u.id, u.ativo) = (alvo, true)
     for update of u;
  if not found then
    return 'ausente';
  end if;
  if (conta.convidado, lower(conta.email)) is distinct from
     (coalesce(convidado_visto, conta.convidado), lower(coalesce(email_visto, conta.email))) then
    return 'obsoleta';
  end if;

  -- A mudança vem do Entra, não de uma pessoa: a trilha fica sem autor.
  perform set_config('painel.usuario_id', '', true);
  update usuario set convidado = convidado_do_token
   where (id, convidado is distinct from coalesce(convidado_do_token, convidado)) = (alvo, true);
  if found then
    resultado := 'mudou';
  end if;

  -- Fica: sem decisão, o mesmo perfil que já veio do grupo, ou o acesso externo com prazo
  -- de quem não segue o grupo.
  if segue_o_grupo is null
     or conta.papel_id is not distinct from id_novo and (conta.do_grupo or not segue_o_grupo)
     or not segue_o_grupo and conta.com_prazo then
    return resultado;
  end if;

  if (administra_em_vigor(alvo), novo_administra, exists (
       select 1 from usuario u where (u.id <> alvo, administra_em_vigor(u.id)) = (true, true)
     )) = (true, false, false) then
    perform reter_ultimo_superusuario(alvo, conta.codigo, codigo);
    return 'retido';
  end if;

  -- O grupo decide inteiro: sai a concessão à mão, com autor, acesso externo e prazo.
  update usuario
     set papel_id            = id_novo,
         acesso_irrestrito   = id_novo is not null,
         papel_concedido_por = null,
         papel_concedido_em  = clock_timestamp(),
         externo             = false,
         acesso_expira_em    = null
   where id = alvo;
  return 'mudou';
end;
$$;

alter function aplicar_perfil_do_grupo(uuid, text, boolean, boolean, boolean, text)
  owner to painel_concessao;
revoke all on function aplicar_perfil_do_grupo(uuid, text, boolean, boolean, boolean, text)
  from public;
grant execute on function aplicar_perfil_do_grupo(uuid, text, boolean, boolean, boolean, text)
  to painel_app;

revoke create on schema public from painel_concessao;
