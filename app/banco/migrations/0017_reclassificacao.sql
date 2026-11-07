-- O pedido de reclassificação. A ficha mantém a classificação atual até a Arquitetura decidir.

create table pedido_de_reclassificacao (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  respostas_do_registro jsonb not null,
  natureza text references natureza(codigo),
  pai_id uuid references ativo(id),
  subtipo_extensao text,
  parte_de_id uuid references ativo(id),
  modelo_gestao text not null references modelo_gestao(codigo),
  triagem text[] not null,
  profundidade text not null references profundidade(codigo),
  areas uuid[] not null,
  justificativa text not null check (length(trim(justificativa)) >= 10),
  divergencia_id text,
  divergencia_assinatura text,
  situacao text not null default 'pendente' check (situacao in ('pendente', 'aprovado', 'recusado')),
  pedido_por uuid not null references usuario(id),
  pedido_em timestamptz not null default now(),
  decidido_por uuid references usuario(id),
  decidido_em timestamptz,
  motivo_da_decisao text,
  constraint decisao_completa check (
    (situacao = 'pendente') = (decidido_em is null)
    and (situacao = 'pendente') = (decidido_por is null)
  )
);
create unique index um_pedido_pendente on pedido_de_reclassificacao (ativo_id) where situacao = 'pendente';
create index pedido_por_situacao on pedido_de_reclassificacao (situacao, pedido_em);
comment on column pedido_de_reclassificacao.divergencia_id is
  'A divergência que motivou o pedido: fica resolvida enquanto ele vale e reabre se for recusado.';

grant select, insert, update on pedido_de_reclassificacao to painel_app;
