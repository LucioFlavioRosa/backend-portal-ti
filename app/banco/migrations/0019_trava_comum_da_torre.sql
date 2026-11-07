-- Remover uma torre e conceder acesso a ela esperam uma pela outra.
--
-- `usuario_escopo.valor` não tem chave estrangeira para `torre`. Sem esta trava, a
-- remoção contava zero acessos enquanto a concessão gravava um, e o acesso ficava
-- apontando para uma torre que não existe: recriada com o mesmo nome, ela herdaria o
-- acesso, porque o id nasce do nome. Prova em `tests/test_estrutura_em_paralelo.py`.

create function chave_da_torre(torre text)
returns bigint language sql immutable set search_path = public as $$
  select hashtextextended('torre:' || torre, 0);
$$;
revoke all on function chave_da_torre(text) from public;
grant execute on function chave_da_torre(text) to painel_app, painel_concessao;

-- A concessão chama esta função antes de gravar o escopo, e a trava vale até o fim da
-- transação dela. Volátil: função `stable` não pode tomar trava.
create or replace function torre_desconhecida(torres text[])
returns text language plpgsql volatile set search_path = public as $$
declare
  t text;
begin
  -- Em ordem: duas concessões com as mesmas torres não se travam em cruz.
  for t in select distinct x from unnest(torres) as x order by 1 loop
    perform pg_advisory_xact_lock(chave_da_torre(t));
  end loop;
  return (
    select x from unnest(torres) as x
     where not exists (select 1 from torre where id = x and ativo)
     limit 1
  );
end;
$$;
