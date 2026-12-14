-- Liga cada líder da torre a uma pessoa do cadastro (rodada de correções, 13/12/2026,
-- CA-284, P98, assunção A1). Só dados; a coluna nasceu na 0048.
--
-- Vale para toda torre: as linhas que a 0044 copiou e as torres que ainda só têm o texto
-- antigo em `torre.lider`. O nome casa pela mesma regra de `nome_normalizado` do domínio
-- (sem acento, minúsculo, todo espaço, tabulação e quebra de linha colapsados).
--   1. A torre com texto e sem linha ganha a linha, com o texto de espaços colapsados.
--   2. Cada nome sem nenhuma pessoa cria UMA pessoa sem e-mail, mesmo em várias torres.
--   3. O líder com uma só pessoa candidata fica com ela. Com mais de uma (nome ambíguo),
--      fica sem pessoa e sai em `python -m app.comandos.relatorio_de_lideres`.
-- `torre.lider` não muda e não é mais mostrado. Rodar de novo não muda nada.

create or replace function pg_temp.nome_normalizado(texto text) returns text
language sql immutable as $f$
  select btrim(regexp_replace(lower(translate(coalesce(texto, ''),
    'ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑÝáàâãäéèêëíìîïóòôõöúùûüçñýÿ',
    'AAAAAEEEEIIIIOOOOOUUUUCNYaaaaaeeeeiiiiooooouuuucnyy')), '[[:space:]]+', ' ', 'g'))
$f$;

-- 1. A torre que só tem o texto antigo.
with texto_antigo as (
  select id as torre_id, btrim(regexp_replace(lider, '[[:space:]]+', ' ', 'g')) as nome
    from torre
   where not business_partners
     and not exists (select 1 from lider_da_torre l where l.torre_id = torre.id)
)
insert into lider_da_torre (torre_id, nome, ordem)
select torre_id, nome, 1 from texto_antigo where nome <> '';

-- 2. Uma pessoa por nome que ninguém do cadastro tem.
with sem_pessoa as (
  select pg_temp.nome_normalizado(l.nome) as chave, min(l.nome) as nome
    from lider_da_torre l
   where l.pessoa_id is null
     and l.ativo
     and not exists (
       select 1 from pessoa p
        where pg_temp.nome_normalizado(p.nome) = pg_temp.nome_normalizado(l.nome)
     )
   group by 1
)
insert into pessoa (nome) select nome from sem_pessoa;

-- 3. O líder fica com a única pessoa do nome; a mesma pessoa, uma vez por torre.
with candidatas as (
  select l.id as lider_id, l.torre_id, (array_agg(p.id))[1] as pessoa_id, count(*) as quantas
    from lider_da_torre l
    join pessoa p on pg_temp.nome_normalizado(p.nome) = pg_temp.nome_normalizado(l.nome)
   where l.pessoa_id is null and l.ativo
   group by l.id, l.torre_id
),
unicas as (
  select distinct on (torre_id, pessoa_id) lider_id, torre_id, pessoa_id
    from candidatas
   where quantas = 1
   order by torre_id, pessoa_id, lider_id
)
update lider_da_torre l
   set pessoa_id = u.pessoa_id
  from unicas u
 where l.id = u.lider_id
   and not exists (
     select 1 from lider_da_torre o
      where o.torre_id = u.torre_id and o.pessoa_id = u.pessoa_id and o.ativo
   );
