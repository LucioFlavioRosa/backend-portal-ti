-- O Mapa de funções passa a se editar na aplicação, na aba "Mapa de funções" da Organização
-- (CA-410 a CA-414). A divisão é o `bloco_de_capability`; a subdivisão, a `funcao`.
-- Nenhum dado muda: os ids, os nomes e a ordem de hoje ficam. Rodar de novo não muda nada.
--
-- `nome_normalizado` é preenchido pela aplicação com `dominio/nome_do_ativo.nome_normalizado`,
-- a mesma regra com que a planilha acha a função pelo nome. Aqui ela é repetida em SQL (como
-- na 0051: a infra não tem `unaccent`) para preencher as linhas de hoje e, por gatilho, a linha
-- que outra migration inserir sem ela (a 0043 rodada de novo, por exemplo).

create or replace function mapa_espacos_colapsados(texto text) returns text
language sql immutable as $f$
  select btrim(regexp_replace(coalesce(texto, ''),
    '[\t\n\v\f\r\u001c-\u001f \u0085   -     　]+',
    ' ', 'g'))
$f$;

create or replace function mapa_nome_normalizado(texto text) returns text
language sql immutable as $f$
  select mapa_espacos_colapsados(lower(regexp_replace(normalize(coalesce(texto, ''), NFD),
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

update bloco_de_capability set nome_normalizado = mapa_nome_normalizado(nome)
 where nome_normalizado is distinct from mapa_nome_normalizado(nome);
update funcao set nome_normalizado = mapa_nome_normalizado(nome)
 where nome_normalizado is distinct from mapa_nome_normalizado(nome);

alter table bloco_de_capability alter column nome_normalizado set not null;
alter table funcao alter column nome_normalizado set not null;

-- Quem insere sem `nome_normalizado` (as migrations de carga) ganha o da regra; o que a
-- aplicação manda fica como está.
create or replace function mapa_preencher_nome_normalizado() returns trigger
language plpgsql as $f$
begin
  if new.nome_normalizado is null then
    new.nome_normalizado := mapa_nome_normalizado(new.nome);
  end if;
  return new;
end
$f$;
drop trigger if exists bloco_de_capability_nome_normalizado on bloco_de_capability;
create trigger bloco_de_capability_nome_normalizado before insert on bloco_de_capability
  for each row execute function mapa_preencher_nome_normalizado();
drop trigger if exists funcao_nome_normalizado on funcao;
create trigger funcao_nome_normalizado before insert on funcao
  for each row execute function mapa_preencher_nome_normalizado();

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
