-- O perfil vem do grupo do Entra (`PERFIS_PELO_ENTRA`, PERFIS-E-PERMISSOES.md §8).
--
-- O login lê o grupo no token e chama esta função. `painel_app` não altera `papel_id`
-- (0003), e `conceder_acesso` (0004) exige quem administre acessos e proíbe mexer em si
-- mesmo: nenhuma das duas serve a quem acabou de entrar. Esta é a única porta de escrita
-- do perfil fora da tela de Acessos, e só pelo login.
--
-- O grupo é a única fonte de acesso: aplicar o perfil também limpa o prazo e a marca de externo.
--
-- Sem tabela e sem coluna: o perfil é `papel_id`, e `papel_concedido_por` nulo quer dizer
-- "veio do grupo", como no superusuário inicial (0039). A auditoria é a de sempre: o
-- gatilho de `usuario` (0002) grava a troca de `papel_id`, com o autor nulo.

create or replace function aplicar_perfil_do_grupo(alvo uuid, codigo_do_papel text)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_do_papel    smallint;
  papel_anterior smallint;
  ativa          boolean;
  era_externo    boolean;
  expirava_em    date;
  primeiro_perfil boolean;
begin
  select papel_id, ativo, externo, acesso_expira_em
    into papel_anterior, ativa, era_externo, expirava_em
    from usuario where id = alvo for update;
  select papel_anterior is null and papel_concedido_em is null
    into primeiro_perfil from usuario where id = alvo;
  if not found or not ativa then
    return false;
  end if;

  if codigo_do_papel is not null then
    select id into id_do_papel from papel where codigo = codigo_do_papel and ativo;
    if id_do_papel is null then
      raise exception 'Papel desconhecido ou inativo: %', codigo_do_papel;
    end if;
  end if;

  -- Quem está no grupo entra: o prazo e a marca de externo de uma concessão antiga caem, ou a
  -- conta seguiria recusada (`acesso_expirado`) estando no grupo.
  if id_do_papel is not distinct from papel_anterior
     and not (id_do_papel is not null and (era_externo or expirava_em is not null)) then
    return false;
  end if;

  -- A troca é do grupo, não de uma pessoa: um autor deixado por outro passo da transação
  -- não pode ser atribuído a ela.
  perform set_config('painel.usuario_id', '', true);

  -- O escopo nunca é apagado nem ampliado por aqui: quem sai do grupo e volta segue
  -- restrito às torres de antes. Só a conta que nunca teve perfil entra com o alcance total.
  -- Trocar de perfil também derruba as sessões abertas, para uma chamada direta da função
  -- não deixar o cookie antigo valendo.
  update usuario
     set papel_id            = id_do_papel,
         acesso_irrestrito   = acesso_irrestrito or (id_do_papel is not null and primeiro_perfil),
         externo             = false,
         acesso_expira_em    = null,
         papel_concedido_por = null,
         papel_concedido_em  = clock_timestamp(),
         sessoes_validas_desde = case when id_do_papel is distinct from papel_anterior
                                      then clock_timestamp() else sessoes_validas_desde end
   where id = alvo;

  return true;
end;
$$;

grant update (sessoes_validas_desde) on usuario to painel_concessao;

-- O Postgres exige CREATE do novo dono na transferência; revogado em seguida (como na 0039).
grant create on schema public to painel_concessao;
alter function aplicar_perfil_do_grupo(uuid, text) owner to painel_concessao;
revoke create on schema public from painel_concessao;
revoke all on function aplicar_perfil_do_grupo(uuid, text) from public;
grant execute on function aplicar_perfil_do_grupo(uuid, text) to painel_app;
