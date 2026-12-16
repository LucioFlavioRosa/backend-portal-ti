-- O Mapa de funções passa a se editar na aplicação, na aba "Mapa de funções" da Organização
-- (CA-410 a CA-414). A divisão é o `bloco_de_capability`; a subdivisão, a `funcao`.
-- Nenhum dado muda: os ids, os nomes e a ordem de hoje ficam. Rodar de novo não muda nada.
--
-- `nome_normalizado` é preenchido pela aplicação com `dominio/nome_do_ativo.nome_normalizado`,
-- a mesma regra com que a planilha acha a função pelo nome. Aqui ela é repetida em SQL (como
-- na 0051: a infra não tem `unaccent`) para preencher as linhas de hoje e, por gatilho, a linha
-- que outra migration inserir sem ela (a 0043 rodada de novo, por exemplo).
--
-- Reaplicar a 0043 depois de editar o mapa pela aplicação NÃO é suportado: ela insere de novo
-- `tecnicas` e `T001` a `T012` e renomeia P034, P045, P057 e P061, mesmo o que foi excluído
-- (e guardado em `codigo_retirado`) ou renomeado. A exclusão tolera o código já retirado.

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

-- Quem grava o nome sem `nome_normalizado` (as migrations de carga, um `update` só do nome)
-- ganha o da regra; o que a aplicação manda fica como está.
create or replace function mapa_preencher_nome_normalizado() returns trigger
language plpgsql as $f$
begin
  if tg_op = 'INSERT' and new.nome_normalizado is null
     or tg_op = 'UPDATE' and new.nome is distinct from old.nome
        and new.nome_normalizado is not distinct from old.nome_normalizado then
    new.nome_normalizado := mapa_nome_normalizado(new.nome);
  end if;
  return new;
end
$f$;
drop trigger if exists bloco_de_capability_nome_normalizado on bloco_de_capability;
create trigger bloco_de_capability_nome_normalizado
  before insert or update of nome on bloco_de_capability
  for each row execute function mapa_preencher_nome_normalizado();
drop trigger if exists funcao_nome_normalizado on funcao;
create trigger funcao_nome_normalizado before insert or update of nome on funcao
  for each row execute function mapa_preencher_nome_normalizado();

revoke all on function mapa_espacos_colapsados(text) from public;
revoke all on function mapa_nome_normalizado(text) from public;
revoke all on function mapa_preencher_nome_normalizado() from public;
-- O gatilho chama a regra com o papel de quem grava.
grant execute on function mapa_espacos_colapsados(text), mapa_nome_normalizado(text)
  to painel_app;

-- O índice garante o nome único dentro do nível: a divisão entre as divisões, a subdivisão
-- dentro da divisão. A aplicação vai além e não deixa a subdivisão nova ou renomeada repetir
-- o nome de nenhuma outra do mapa (a planilha acha a função pelo nome no mapa todo). O
-- índice não é global só porque a carga já repete "Controle de execução" em Operação (P075)
-- e em Serviço de campo (P082) (PENDENCIAS P143).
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

-- Id nunca se reaproveita: um pedido antigo (transferência, edição) com o id de uma caixa
-- excluída não pode cair numa caixa nova. A subdivisão nova tira o número desta sequência,
-- que começa depois do maior `P` de hoje e nunca volta.
create sequence if not exists funcao_numero_seq;
select setval(
  'funcao_numero_seq',
  greatest(
    (select coalesce(max(substring(id from 2)::int), 0) from funcao where id ~ '^P[0-9]+$'),
    (select case when is_called then last_value else 0 end from funcao_numero_seq),
    1
  ),
  (select coalesce(max(substring(id from 2)::int), 0) from funcao where id ~ '^P[0-9]+$') > 0
    or (select is_called from funcao_numero_seq)
);
grant usage on sequence funcao_numero_seq to painel_app;

-- O código da divisão excluída fica guardado e não volta para uma divisão nova.
create table if not exists codigo_retirado (
  nivel text not null check (nivel in ('divisao', 'subdivisao')),
  id text not null,
  retirado_em timestamptz not null default now(),
  primary key (nivel, id)
);
comment on table codigo_retirado is
  'Id de divisão ou subdivisão excluída do Mapa de funções: não volta para caixa nova.';
grant select, insert on codigo_retirado to painel_app;
