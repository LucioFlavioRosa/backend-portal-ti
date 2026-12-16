-- O Mapa de funções passa a se editar na aplicação, na aba "Mapa de funções" da Organização
-- (CA-410 a CA-414). A divisão é o `bloco_de_capability`; a subdivisão, a `funcao`.
-- Nenhum dado muda: os ids, os nomes e a ordem de hoje ficam. Rodar de novo não muda nada.
--
-- `nome_normalizado` é preenchido pela aplicação com `dominio/nome_do_ativo.nome_normalizado`,
-- a mesma regra com que a planilha acha a função pelo nome. Aqui ela é repetida em SQL só para
-- preencher as linhas de hoje, como na 0051: a infra não tem `unaccent`.

create or replace function pg_temp.espacos_colapsados(texto text) returns text
language sql immutable as $f$
  select btrim(regexp_replace(coalesce(texto, ''),
    '[\t\n\v\f\r\u001c-\u001f \u0085   -     　]+',
    ' ', 'g'))
$f$;

create or replace function pg_temp.nome_normalizado(texto text) returns text
language sql immutable as $f$
  select pg_temp.espacos_colapsados(lower(regexp_replace(normalize(coalesce(texto, ''), NFD),
    '[̀-ͯ᪰-᫿᷀-᷿⃐-⃿︠-︯]', '', 'g')))
$f$;

alter table bloco_de_capability
  add column if not exists versao int not null default 1,
  add column if not exists atualizado_em timestamptz not null default now(),
  add column if not exists nome_normalizado text;
alter table funcao
  add column if not exists versao int not null default 1,
  add column if not exists atualizado_em timestamptz not null default now(),
  add column if not exists nome_normalizado text;

update bloco_de_capability set nome_normalizado = pg_temp.nome_normalizado(nome)
 where nome_normalizado is distinct from pg_temp.nome_normalizado(nome);
update funcao set nome_normalizado = pg_temp.nome_normalizado(nome)
 where nome_normalizado is distinct from pg_temp.nome_normalizado(nome);

alter table bloco_de_capability alter column nome_normalizado set not null;
alter table funcao alter column nome_normalizado set not null;

-- O nome não se repete no mesmo nível: a divisão entre as divisões, a subdivisão dentro da
-- divisão. Entre divisões a subdivisão pode repetir ("Controle de execução" está em Operação e
-- em Serviço de campo); a planilha recusa o nome ambíguo e manda escolher pela ficha.
create unique index if not exists bloco_de_capability_nome_unico
  on bloco_de_capability (nome_normalizado);
create unique index if not exists funcao_nome_unico_na_divisao
  on funcao (bloco_id, nome_normalizado);

comment on table bloco_de_capability is
  'Divisão do Mapa de funções: editada na aplicação (aba Mapa de funções da Organização).';
comment on table funcao is
  'Subdivisão do Mapa de funções (função de negócio): editada na aplicação. O id não muda ao renomear nem ao mudar de divisão.';
comment on column funcao.nome_normalizado is
  'Preenchido pela aplicação com a regra de dominio/nome_do_ativo.nome_normalizado: sem acento, minúsculo, espaços colapsados.';
comment on column bloco_de_capability.nome_normalizado is
  'Preenchido pela aplicação com a regra de dominio/nome_do_ativo.nome_normalizado: sem acento, minúsculo, espaços colapsados.';

-- Só caixa vazia se apaga: a chave estrangeira de `funcao`, `ativo_funcao` e
-- `ativo_impacto_funcao` barra o resto.
grant insert, update, delete on bloco_de_capability, funcao to painel_app;
