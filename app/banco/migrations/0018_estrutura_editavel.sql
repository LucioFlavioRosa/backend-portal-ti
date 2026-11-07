-- O organograma do Tech for Business se edita na página: ordem das caixas, o grupo
-- dos business partners e a caixa fixa do líder. Nada é semeado: o banco nasce vazio.

alter table torre add column ordem int not null default 0;
alter table torre add column business_partners boolean not null default false;
alter table n2 add column ordem int not null default 0;

-- Os BPs são um grupo só, sem líder, ligado direto ao líder da TI.
create unique index torre_um_grupo_de_bps on torre (business_partners) where business_partners;

-- Uma linha só: a chave é sempre `true`.
create table lider_da_ti (
  id boolean primary key default true check (id),
  nome text not null,
  cargo text,
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);

comment on column torre.business_partners is 'O grupo dos BPs: sem líder; cada N2 dele é um BP.';
comment on column torre.ordem is 'Posição da esquerda para a direita no organograma; empate ordena pelo nome.';

grant select, insert, update on lider_da_ti to painel_app;
-- Só caixa vazia se apaga: a chave estrangeira de `ativo` e de `n2` barra o resto.
grant delete on torre, n2 to painel_app;
