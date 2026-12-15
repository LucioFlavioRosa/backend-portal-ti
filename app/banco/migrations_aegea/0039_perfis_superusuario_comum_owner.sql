-- Versão da Aegea de migrations/0039_perfis_superusuario_comum_owner.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- Perfis: superusuário, comum e owner automático (PERFIS-E-PERMISSOES.md).
--
-- Superusuário vê e edita tudo, inclusive acessos e perfis. Comum só lê. Owner não é
-- perfil: é quem responde (técnico ou negócio) pelo ativo e tem conta ligada, e edita
-- aquele ativo. Os papéis antigos deixam de valer no mesmo deploy:
--   * cada atribuição antiga é copiada para `papel_atribuicao_anterior`, para poder voltar;
--   * quem ADMINISTRAVA ACESSOS (papel antigo com `administra_acessos`) vira superusuário:
--     na Aegea não há quem grave o e-mail do primeiro superusuário no banco, e sem esta regra
--     o portal ficaria sem ninguém que libere acesso depois do deploy;
--   * os demais, que tinham papel antigo, passam a Comum;
--   * os papéis antigos ficam inativos, sem apagar nenhuma linha.
-- `promover_superusuario_inicial` continua existindo, para a configuração do servidor
-- (`SUPERUSUARIO_INICIAL_EMAIL`) recuperar o acesso se todos se perderem.
-- Rodar de novo não muda nada.

insert into papel (codigo, nome, le_inventario, registra_ativo, edita_ficha_propria,
                   edita_ficha_da_torre, edita_qualquer_ficha, define_responsaveis,
                   classifica_fila, decide_reclassificacao, aprova_selo_de_qualquer_ficha,
                   cadastra_tecnologia, define_radar, aceita_excecao, resolve_divergencia,
                   administra_acessos, administra_dicionarios, certifica_ficha,
                   mantem_identificadores, importa_varredura)
values
  ('superusuario', 'Superusuário',
   true, true, true, true, true, true, true, true, true, true,
   true, true, true, true, true, true, true, true),
  ('comum', 'Comum',
   true, false, false, false, false, false, false, false, false, false,
   false, false, false, false, false, false, false, false)
on conflict (codigo) do nothing;

-- A cópia das atribuições antigas: só se lê e se acrescenta, nunca se apaga.
create table if not exists papel_atribuicao_anterior (
  usuario_id          uuid primary key references usuario(id),
  papel_codigo        text not null,
  acesso_irrestrito   boolean not null,
  externo             boolean not null,
  acesso_expira_em    date,
  torres              text[] not null default '{}',
  papel_concedido_por uuid references usuario(id),
  papel_concedido_em  timestamptz,
  copiada_em          timestamptz not null default now(),
  -- O carimbo da concessão Comum feita por esta migration: a reversão só devolve o papel
  -- antigo a quem ainda está exatamente com ela.
  comum_concedido_em  timestamptz
);
alter table papel_atribuicao_anterior add column if not exists comum_concedido_em timestamptz;
comment on table papel_atribuicao_anterior is
  'O papel de cada pessoa antes dos perfis superusuário, comum e owner (0039). Para voltar atrás.';

insert into papel_atribuicao_anterior (usuario_id, papel_codigo, acesso_irrestrito, externo,
                                       acesso_expira_em, torres, papel_concedido_por,
                                       papel_concedido_em)
select u.id, p.codigo, u.acesso_irrestrito, u.externo, u.acesso_expira_em,
       coalesce(array(select e.valor from usuario_escopo e
                       where e.usuario_id = u.id and e.dimensao = 'torre'
                       order by e.valor), '{}'),
       u.papel_concedido_por, u.papel_concedido_em
  from usuario u
  join papel p on p.id = u.papel_id
 where p.codigo not in ('superusuario', 'comum')
on conflict (usuario_id) do nothing;

-- Quem administrava acessos vira superusuário, antes de os demais virarem Comum.
update usuario u
   set papel_id            = (select id from papel where codigo = 'superusuario'),
       acesso_irrestrito   = true,
       externo             = false,
       acesso_expira_em    = null,
       papel_concedido_por = null,
       papel_concedido_em  = clock_timestamp()
 where u.ativo
   and u.papel_id in (select id from papel
                       where administra_acessos and ativo
                         and codigo not in ('superusuario', 'comum'));

-- Os demais, com papel antigo, viram Comum. O escopo de torres fica guardado, sem uso.
update usuario
   set papel_id           = (select id from papel where codigo = 'comum'),
       papel_concedido_em = clock_timestamp()
 where papel_id in (select id from papel where codigo not in ('superusuario', 'comum'));

update papel_atribuicao_anterior c
   set comum_concedido_em = u.papel_concedido_em
  from usuario u
 where u.id = c.usuario_id
   and u.papel_id = (select id from papel where codigo = 'comum')
   and c.comum_concedido_em is null;

update papel set ativo = false where codigo not in ('superusuario', 'comum') and ativo;

-- Perguntas restritas: só o superusuário lê e grava. Vale também para a retirada que era
-- restrita, que esconde o histórico e as evidências antigas. A restrição antiga fica guardada.
create table if not exists pergunta_restricao_anterior (
  pergunta_id text primary key references pergunta(id),
  restrita_a  text[],
  copiada_em  timestamptz not null default now()
);
comment on table pergunta_restricao_anterior is
  'Quem lia cada pergunta restrita antes dos perfis (0039). Para voltar atrás.';

insert into pergunta_restricao_anterior (pergunta_id, restrita_a)
select id, restrita_a from pergunta where cardinality(restrita_a) > 0
on conflict (pergunta_id) do nothing;

update pergunta
   set restrita_a = array['superusuario']
 where cardinality(restrita_a) > 0
   and restrita_a is distinct from array['superusuario'];

-- O e-mail do primeiro superusuário, gravado pelo administrador do banco no deploy. A
-- aplicação não lê nem grava esta tabela: só a função de promoção a lê, e o e-mail do
-- login precisa bater com ela e com `SUPERUSUARIO_INICIAL_EMAIL`. Uma credencial vazada
-- da aplicação não promove ninguém.
create table if not exists superusuario_inicial (
  unica      boolean primary key default true check (unica),
  email      text not null check (btrim(email) <> ''),
  gravado_em timestamptz not null default now()
);
comment on table superusuario_inicial is
  'O e-mail do primeiro superusuário (0039). Só o administrador do banco grava.';

-- Quem é do grupo do Entra e não é de fora entra como Comum (no lugar da Leitura, 0036).
create or replace function conceder_comum_ao_membro_do_grupo(alvo uuid)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_do_comum smallint;
begin
  select id into id_do_comum from papel where codigo = 'comum' and ativo;
  if id_do_comum is null then
    return false;
  end if;

  update usuario
     set papel_id           = id_do_comum,
         acesso_irrestrito  = true,
         papel_concedido_em = clock_timestamp()
   where id = alvo
     and ativo
     and papel_id is null
     and papel_concedido_em is null;

  return found;
end;
$$;

-- O primeiro superusuário. Só age se o e-mail configurado no servidor bater com o de
-- `superusuario_inicial` e se não houver nenhum superusuário ativo: depois que existe um,
-- remover o perfil de uma conta não a faz voltar sozinha. Se todos se perderem, gravar o
-- e-mail nos dois lugares e entrar de novo recupera o acesso.
create or replace function promover_superusuario_inicial(alvo uuid, email_configurado text)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_do_superusuario smallint;
  email_do_banco     text;
begin
  if nullif(trim(coalesce(email_configurado, '')), '') is null then
    return false;
  end if;

  -- O que o administrador do banco gravou; o parâmetro sozinho não basta.
  select lower(trim(email::text)) into email_do_banco from superusuario_inicial;
  if email_do_banco is null or email_do_banco <> lower(trim(email_configurado)) then
    return false;
  end if;

  select id into id_do_superusuario from papel where codigo = 'superusuario' and ativo;
  if id_do_superusuario is null then
    return false;
  end if;

  -- Dois primeiros logins ao mesmo tempo: o cadeado dos administradores os enfileira.
  perform pg_advisory_xact_lock(chave_do_cadeado_de_administradores());

  if exists (
    select 1 from usuario u
     where u.ativo and u.papel_id = id_do_superusuario
  ) then
    return false;
  end if;

  update usuario
     set papel_id            = id_do_superusuario,
         acesso_irrestrito   = true,
         externo             = false,
         acesso_expira_em    = null,
         papel_concedido_por = null,
         papel_concedido_em  = clock_timestamp()
   where id = alvo
     and ativo
     and lower(email) = lower(trim(email_configurado));

  return found;
end;
$$;

