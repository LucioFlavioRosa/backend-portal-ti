-- O "Não sei" dos campos do registro que não são pergunta do catálogo (rodada FN, etapa FN-1,
-- decisão D2, CA-303 e CA-309).
--
-- A marca é a resposta "Não sei" de uma pessoa: quem respondeu e quando ficam na trilha
-- (`ativo_auditoria`, gatilho `registrar_alteracao` da 0011), que já grava esta coluna. Nenhum
-- ativo que já existe recebe marca: o padrão é a lista vazia, e vazio continua sendo "ninguém
-- respondeu". O código `confirmar` de onde roda e da situação também continua sendo isso, e
-- não vira "Não sei".
--
-- A lista fechada é a de `app/dominio/nao_sei.py` (`CAMPOS_COM_NAO_SEI`). Mudar uma muda a
-- outra, com migration nova.
--
-- Direitos: nenhum novo. O `grant select, insert, update on ativo` da 0010 é por tabela e
-- cobre a coluna.

alter table ativo
  add column campos_nao_sei text[] not null default '{}';

alter table ativo
  add constraint ativo_campos_nao_sei_da_lista check (
    campos_nao_sei <@ array[
      'familia', 'natureza_declarada', 'fornecedor',
      'torre', 'lider_da_torre', 'n2', 'responsavel_tecnico', 'bp', 'responsavel_negocio',
      'criticidade', 'tolerancia',
      'funcoes',
      'empresa_terceira', 'acesso_canal',
      'onde_roda'
    ]::text[]
  );

-- Um código só uma vez: a contagem da lista é a contagem dos distintos.
create or replace function campos_nao_sei_sem_repeticao(campos text[]) returns boolean
language sql immutable as $$
  select coalesce(cardinality(campos), 0)
       = (select count(distinct c) from unnest(campos) as c)
$$;

alter table ativo
  add constraint ativo_campos_nao_sei_sem_repeticao check (
    campos_nao_sei_sem_repeticao(campos_nao_sei)
  );

comment on column ativo.campos_nao_sei is
  'Os campos do registro em que uma pessoa respondeu "Não sei". Quem e quando ficam na '
  'trilha (ativo_auditoria). Responder o campo tira a marca; o campo nunca guarda o valor e '
  'a marca ao mesmo tempo.';
