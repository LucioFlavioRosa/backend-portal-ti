-- Versão da Aegea de migrations/0051_lider_da_torre_vira_pessoa.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- Liga cada líder da torre a uma pessoa do cadastro (rodada de correções, 13/12/2026,
-- CA-284, P98, assunção A1). Só dados; a coluna nasceu na 0048.
--
-- Vale para toda torre: as linhas que a 0044 copiou e as torres que ainda só têm o texto
-- antigo em `torre.lider`. O nome casa pela regra de `dominio/nome_do_ativo.nome_normalizado`:
-- NFD sem as marcas combinantes, minúsculo, e todo espaço que o Python separa (tabulação,
-- quebra de linha, espaço sem quebra U+00A0 e os outros) colapsado num só. A infra não tem
-- `unaccent` (0010), por isso `normalize` e a retirada das marcas.
--   1. A torre com texto e sem linha ganha a linha, com os espaços colapsados.
--   2. Cada nome sem nenhuma pessoa cria UMA pessoa sem e-mail, mesmo em várias torres, com
--      o nome de espaços colapsados.
--   3. O líder com uma só pessoa candidata fica com ela; duas linhas da mesma torre que caem
--      na mesma pessoa ficam ambas com ela. Com mais de uma candidata (nome ambíguo), fica
--      sem pessoa e sai em `python -m app.comandos.relatorio_de_lideres`.
-- A torre que já tem mais de um líder fica com todos, cada um ligado à sua pessoa: o sistema
-- não escolhe, e o relatório pede a escolha. `torre.lider` não muda e não é mais mostrado.
-- Rodar de novo não muda nada.

create or replace function pg_temp.espacos_colapsados(texto text) returns text
language sql immutable as $f$
  select btrim(regexp_replace(coalesce(texto, ''),
    '[\t\n\v\f\r\u001c-\u001f \u0085   -     　]+',
    ' ', 'g'))
$f$;

create or replace function pg_temp.nome_normalizado(texto text) returns text
language sql immutable as $f$
  select pg_temp.espacos_colapsados(lower(regexp_replace(normalize(coalesce(texto, ''), NFD),
    '[̀-ͯ᪰-᪽᷀-᷿⃐-⃜︠-︯]', '', 'g')))
$f$;

-- 1. A torre que só tem o texto antigo.
with texto_antigo as (
  select id as torre_id, pg_temp.espacos_colapsados(lider) as nome
    from torre
   where not business_partners
     and not exists (select 1 from lider_da_torre l where l.torre_id = torre.id)
)
insert into lider_da_torre (torre_id, nome, ordem)
select torre_id, nome, 1 from texto_antigo where nome <> '';

-- 2. Uma pessoa por nome que ninguém do cadastro tem.
with sem_pessoa as (
  select pg_temp.nome_normalizado(l.nome) as chave,
         min(pg_temp.espacos_colapsados(l.nome)) as nome
    from lider_da_torre l
   where l.pessoa_id is null
     and l.ativo
     and pg_temp.nome_normalizado(l.nome) <> ''
     and not exists (
       select 1 from pessoa p
        where pg_temp.nome_normalizado(p.nome) = pg_temp.nome_normalizado(l.nome)
     )
   group by 1
)
insert into pessoa (nome) select nome from sem_pessoa;

-- 3. O líder fica com a única pessoa do nome.
with candidatas as (
  select l.id as lider_id, (array_agg(p.id))[1] as pessoa_id, count(*) as quantas
    from lider_da_torre l
    join pessoa p on pg_temp.nome_normalizado(p.nome) = pg_temp.nome_normalizado(l.nome)
   where l.pessoa_id is null and l.ativo
   group by l.id
)
update lider_da_torre l
   set pessoa_id = c.pessoa_id
  from candidatas c
 where l.id = c.lider_id
   and c.quantas = 1;
