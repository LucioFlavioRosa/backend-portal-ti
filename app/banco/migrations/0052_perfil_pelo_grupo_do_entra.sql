-- O perfil pelo grupo do Entra ID (etapa GRP, PERFIS-E-PERMISSOES.md §8, P113).
--
-- Com `PERFIS_PELO_ENTRA` ligado, a aplicação decide o perfil pelos grupos da pessoa e o
-- aplica por esta função, a cada login e a cada releitura (5 minutos). Só cria a função: sem
-- tabela nem coluna. Como `conceder_acesso`, não é fronteira de autorização; é integridade e
-- trilha:
--   * troca ou tira o perfil, e a trilha sai pelo gatilho da 0002, sem autor (veio do Entra);
--   * nunca deixa o portal sem superusuário ativo (cadeado da 0004): devolve false, mantém o
--     perfil e registra uma linha `perfil_do_grupo_retido` na trilha, uma vez por episódio;
--   * não toca em conta desativada nem no externo do fluxo manual (`externo`, com prazo).
-- Rodar de novo não muda nada.

grant create on schema public to painel_concessao;

-- A linha de "perfil mantido": quem a grava é a função, como dona; a aplicação só lê.
grant select, insert on usuario_auditoria to painel_concessao;
grant usage on sequence usuario_auditoria_id_seq to painel_concessao;

create or replace function aplicar_perfil_do_grupo(alvo uuid, codigo text)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  id_novo          smallint;
  novo_administra  boolean;
  id_atual         smallint;
  codigo_atual     text;
  atual_administra boolean;
begin
  select p.id, p.administra_acessos into id_novo, novo_administra
    from papel p where p.codigo = aplicar_perfil_do_grupo.codigo and p.ativo;
  -- Código pedido sem perfil ativo achado (com código nulo, os dois são nulos e passa).
  if (id_novo is null) <> (codigo is null) then
    raise exception 'Perfil desconhecido ou inativo: %', codigo;
  end if;

  select u.papel_id, p.codigo, coalesce(p.ativo and p.administra_acessos, false)
    into id_atual, codigo_atual, atual_administra
    from usuario u left join papel p on p.id = u.papel_id
   where u.id = alvo and u.ativo and not u.externo;
  if not found or id_atual is not distinct from id_novo then
    return false;
  end if;

  -- A mudança vem do Entra, não de uma pessoa: a trilha fica sem autor.
  perform set_config('painel.usuario_id', '', true);

  -- Sem perfil novo, o `select into` acima deixa `novo_administra` nulo: conta como false.
  if atual_administra and not coalesce(novo_administra, false) then
    -- `try`: a releitura já carimbou o último acesso de quem pede, e esperar o cadeado
    -- segurando a linha cria deadlock com `conceder_acesso` (0004). A próxima releitura tenta.
    if not pg_try_advisory_xact_lock(chave_do_cadeado_de_administradores())
       or not exists (
         select 1 from usuario u join papel p on p.id = u.papel_id
          where u.ativo and p.ativo and p.administra_acessos and u.id <> alvo
       ) then
      -- Uma linha por episódio: só grava se a última linha da pessoa não for esta.
      insert into usuario_auditoria
        (usuario_id, concedido_por, campo, valor_anterior, valor_novo, origem)
      select alvo, null, 'perfil_do_grupo_retido', codigo_atual, codigo, session_user
       where (select a.campo from usuario_auditoria a
               where a.usuario_id = alvo order by a.id desc limit 1)
             is distinct from 'perfil_do_grupo_retido';
      return false;
    end if;
  end if;

  update usuario
     set papel_id            = id_novo,
         acesso_irrestrito   = id_novo is not null,
         papel_concedido_por = null,
         papel_concedido_em  = clock_timestamp()
   where id = alvo;

  return true;
end;
$$;

alter function aplicar_perfil_do_grupo(uuid, text) owner to painel_concessao;
revoke all on function aplicar_perfil_do_grupo(uuid, text) from public;
grant execute on function aplicar_perfil_do_grupo(uuid, text) to painel_app;

revoke create on schema public from painel_concessao;
