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
set search_path = public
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
