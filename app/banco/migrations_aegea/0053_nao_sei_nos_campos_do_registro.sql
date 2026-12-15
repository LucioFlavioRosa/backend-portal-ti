-- Versão da Aegea de migrations/0053_nao_sei_nos_campos_do_registro.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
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

-- Um código só uma vez: a contagem da lista é a contagem dos distintos. A lista é de uma
-- dimensão só (a vazia não tem dimensão).
create or replace function campos_nao_sei_sem_repeticao(campos text[]) returns boolean
language sql immutable as $$
  select coalesce(array_ndims(campos), 1) = 1
     and coalesce(cardinality(campos), 0)
       = (select count(distinct c) from unnest(campos) as c)
$$;


alter table ativo
  add constraint ativo_campos_nao_sei_sem_repeticao check (
    campos_nao_sei_sem_repeticao(campos_nao_sei)
  );

-- O valor e a marca nunca juntos, nos campos que são coluna do ativo. Os que moram em outra
-- tabela (funções, onde roda) ou no JSON (fornecedor, empresa terceira) ficam com o domínio
-- (`dominio/nao_sei.py`), que todo caminho de escrita chama.
alter table ativo
  add constraint ativo_campos_nao_sei_sem_valor check (
        not ('familia' = any(campos_nao_sei) and familia is not null)
    and not ('natureza_declarada' = any(campos_nao_sei) and natureza_declarada is not null)
    and not ('torre' = any(campos_nao_sei) and torre_id is not null)
    and not ('lider_da_torre' = any(campos_nao_sei) and lider_da_torre_id is not null)
    and not ('n2' = any(campos_nao_sei) and n2_id is not null)
    and not ('responsavel_tecnico' = any(campos_nao_sei) and responsavel_tecnico_id is not null)
    and not ('bp' = any(campos_nao_sei) and (bp_n2_id is not null or bp_nao_se_aplica))
    and not ('responsavel_negocio' = any(campos_nao_sei)
             and (responsavel_negocio_id is not null or responsavel_negocio_nao_se_aplica))
    and not ('criticidade' = any(campos_nao_sei) and criticidade is not null)
    and not ('tolerancia' = any(campos_nao_sei) and tolerancia is not null)
    and not ('acesso_canal' = any(campos_nao_sei) and acesso_canal is not null)
  );

comment on column ativo.campos_nao_sei is
  'Os campos do registro em que uma pessoa respondeu "Não sei". Quem e quando ficam na '
  'trilha (ativo_auditoria). Responder o campo tira a marca; o campo nunca guarda o valor e '
  'a marca ao mesmo tempo.';
