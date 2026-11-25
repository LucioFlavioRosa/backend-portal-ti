-- Leitura para quem é do grupo, concedida por função: `painel_app` não altera `papel_id`
-- (0003), e o UPDATE direto do login dava `permission denied` no primeiro acesso.
--
-- Como `conceder_acesso`, não é fronteira de autorização: quem decide que a pessoa é do
-- grupo e não é externa é a aplicação, pelas claims. A função só garante que a regra
-- nunca troca um papel já concedido, nunca devolve papel a quem teve o seu revogado e
-- nunca age sobre conta desativada.
grant create on schema public to painel_concessao;

create function conceder_leitura_ao_membro_do_grupo(alvo uuid)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_da_leitura smallint;
begin
  select id into id_da_leitura from papel where codigo = 'leitura' and ativo;
  if id_da_leitura is null then
    return false;
  end if;

  update usuario
     set papel_id           = id_da_leitura,
         acesso_irrestrito  = true,
         papel_concedido_em = clock_timestamp()
   where id = alvo
     and ativo
     and papel_id is null
     and papel_concedido_em is null;

  return found;
end;
$$;

alter function conceder_leitura_ao_membro_do_grupo(uuid) owner to painel_concessao;
revoke all on function conceder_leitura_ao_membro_do_grupo(uuid) from public;
grant execute on function conceder_leitura_ao_membro_do_grupo(uuid) to painel_app;

revoke create on schema public from painel_concessao;

-- `pg_temp` por último em TODA função com `search_path` fixo. Sem ele listado, o Postgres
-- procura primeiro no schema temporário da sessão: `painel_app` pode criar uma tabela
-- temporária `usuario` e a função `security definer` passa a ler e escrever nela, com o
-- privilégio do dono (revisão do Codex). Vale também para as funções antigas (0002, 0004,
-- 0007, 0011, 0012, 0014, 0019): migration aplicada não se edita, corrige-se aqui.
do $$
declare
  f record;
begin
  for f in
    select p.oid::regprocedure as assinatura
      from pg_proc p
      join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proconfig is not null
       and 'search_path=public' = any (p.proconfig)
  loop
    execute format('alter function %s set search_path = public, pg_temp', f.assinatura);
  end loop;
end $$;
