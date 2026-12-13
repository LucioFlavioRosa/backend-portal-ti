-- O líder da torre é uma pessoa do cadastro (rodada de correções, 13/12/2026, CA-284, P98).
--
-- Só dados. Para cada torre com o texto antigo em `torre.lider` e nenhuma linha em
-- `lider_da_torre` (as torres criadas depois da 0044 pela tela antiga), acha a pessoa pelo
-- nome normalizado (sem acento, minúsculo, espaços colapsados): com uma só, usa a dela; com
-- nenhuma ou mais de uma, cria a pessoa sem e-mail com o texto (assunção A1). O líder grava
-- o nome da pessoa. `torre.lider` não muda: a coluna fica até a P98. O que foi criado ou
-- ficou ambíguo sai em `python -m app.comandos.relatorio_de_lideres`. Rodar de novo não
-- muda nada: a torre resolvida já tem linha em `lider_da_torre`.
--
-- A normalização cobre os acentos do português: `unaccent` não está liberada na infra.

do $$
declare
  t record;
  candidatas uuid[];
  escolhida uuid;
begin
  for t in
    select torre.id, btrim(torre.lider) as texto
      from torre
     where nullif(btrim(torre.lider), '') is not null
       and not torre.business_partners
       and not exists (select 1 from lider_da_torre l where l.torre_id = torre.id)
     order by torre.id
  loop
    select array_agg(p.id order by p.criado_em, p.id) into candidatas
      from pessoa p
     where translate(lower(btrim(regexp_replace(p.nome, '\s+', ' ', 'g'))),
                     'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn')
         = translate(lower(btrim(regexp_replace(t.texto, '\s+', ' ', 'g'))),
                     'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn');

    if coalesce(array_length(candidatas, 1), 0) = 1 then
      escolhida := candidatas[1];
    else
      insert into pessoa (nome) values (regexp_replace(t.texto, '\s+', ' ', 'g'))
      returning id into escolhida;
    end if;

    insert into lider_da_torre (torre_id, nome, ordem)
    select t.id, p.nome, 1 from pessoa p where p.id = escolhida;
  end loop;
end
$$;
