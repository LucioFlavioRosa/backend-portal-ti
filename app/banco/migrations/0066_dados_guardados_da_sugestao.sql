-- Envio único da varredura bruta: os dados de uma sugestão de identificador ficam guardados até
-- alguém decidir, e entram no ativo ao confirmar, sem subir os arquivos de novo.
--
-- 1. Na simulação, o achado cuja ponta não casou por identificador, mas pode virar sugestão (nome
--    parecido, ou identificador que o grafo da coleta liga), fica aqui em vez de virar só número.
--    O lado pendente é a lista dos identificadores da ponta (`tipo:valor normalizado`), nunca um
--    ativo. Sem prazo (`guardado_ate` nulo), some com a área: ao aplicar, ao falhar ou em 24 h.
-- 2. Ao aplicar, fica só o que tem sugestão pendente, por 30 dias (`guardado_ate`), mais as linhas
--    já casadas de cada ativo nos grupos de fotografia com achado guardado (`base`), para a
--    confirmação refazer a fotografia inteira do ativo que receber. O resto apaga.
-- 3. Os dados são os da área (0061): contagens e marcas, sem dado pessoal. O arquivo nunca fica.
--
-- Depende da 0061 e da 0065.

create table dado_da_sugestao (
  id uuid primary key default gen_random_uuid(),
  importacao_id uuid not null references importacao_da_varredura(id),
  papel text not null check (papel in ('pendente', 'base')),
  ativo_id uuid references ativo(id),
  outro_ativo_id uuid references ativo(id),
  chaves_da_ponta text[] not null default '{}',
  chaves_da_outra text[] not null default '{}',
  grupo text not null check (length(grupo) between 1 and 60),
  chave text not null check (length(chave) between 1 and 500),
  fonte text not null check (fonte in ('databricks', 'azure', 'entra', 'illumio')),
  coletado_em date not null,
  contagens jsonb not null default '{}' check (jsonb_typeof(contagens) = 'object'),
  -- O mesmo achado soma, como na área: o resumo de (papel, ativo, grupo, chave, outro, fonte,
  -- chaves), calculado pelo portal, porque a chave e as listas juntas podem passar do teto do
  -- índice btree.
  assinatura text not null check (assinatura ~ '^[0-9a-f]{64}$'),
  -- Nulo enquanto a importação não é aplicada; depois, até quando o dado fica.
  guardado_ate timestamptz,
  constraint dado_da_sugestao_unico unique (importacao_id, assinatura),
  -- Cada ponta: ou o ativo casado, ou os identificadores pendentes, nunca os dois.
  constraint dado_da_sugestao_ponta check ((ativo_id is null) = (cardinality(chaves_da_ponta) > 0)),
  constraint dado_da_sugestao_outra
    check (outro_ativo_id is null or cardinality(chaves_da_outra) = 0),
  constraint dado_da_sugestao_papel check (
    (papel = 'pendente' and (cardinality(chaves_da_ponta) > 0 or cardinality(chaves_da_outra) > 0))
    or (papel = 'base' and ativo_id is not null and cardinality(chaves_da_ponta) = 0
        and cardinality(chaves_da_outra) = 0 and guardado_ate is not null)
  )
);

-- Confirmar, descartar e contar na ficha procuram pela chave técnica, nos dois lados.
create index dado_da_sugestao_por_chave_da_ponta on dado_da_sugestao using gin (chaves_da_ponta);
create index dado_da_sugestao_por_chave_da_outra on dado_da_sugestao using gin (chaves_da_outra);
-- A limpeza periódica apaga o que venceu.
create index dado_da_sugestao_por_prazo on dado_da_sugestao (guardado_ate)
  where guardado_ate is not null;

-- Guarda de trabalho, não histórico: sai ao confirmar, ao descartar ou ao vencer (30 dias).
grant select, insert, update, delete on dado_da_sugestao to painel_app;
