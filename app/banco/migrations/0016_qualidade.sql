-- Divergência resolvida e selo. Tudo aqui é fato: a aplicação só lê e insere.

create table divergencia_resolvida (
  ativo_id uuid not null references ativo(id),
  divergencia_id text not null,
  assinatura text not null,
  justificativa text,
  via text not null check (via in ('justificativa', 'correcao', 'reclassificacao')),
  pedido_id uuid,
  resolvida_por uuid references usuario(id),
  resolvida_em timestamptz not null default now(),
  primary key (ativo_id, divergencia_id, assinatura)
);
comment on column divergencia_resolvida.assinatura is
  'A resolução vale para estes dados: se mudarem, a divergência reabre.';

create table selo_aprovacao (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  profundidade text not null references profundidade(codigo),
  aprovado_por uuid not null references usuario(id),
  papel_do_aprovador text not null,
  aprovado_em timestamptz not null default now()
);
create index selo_aprovacao_ativo on selo_aprovacao (ativo_id, aprovado_em desc);

create table selo_quebra (
  id bigserial primary key,
  ativo_id uuid not null references ativo(id),
  motivo text not null,
  ocorrida_em timestamptz not null default now(),
  por uuid references usuario(id)
);
create index selo_quebra_ativo on selo_quebra (ativo_id, ocorrida_em desc);

grant select, insert on divergencia_resolvida, selo_aprovacao, selo_quebra to painel_app;
grant usage, select on sequence selo_quebra_id_seq to painel_app;

-- Quem levanta não certifica o próprio levantamento: a regra lê bandeira, não o nome do papel.
alter table papel add column certifica_ficha boolean not null default true;
update papel set certifica_ficha = false where codigo = 'levantamento';
comment on column papel.certifica_ficha is
  'Pode aprovar o selo sendo o aprovador do ativo. Quem levanta não certifica.';