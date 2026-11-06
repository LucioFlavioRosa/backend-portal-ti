-- Quem sustenta e quem usa. Nasce vazia: é cadastrada pela tela de organização.

create table torre (
  id text primary key,
  nome text not null,
  lider text,
  ativo boolean not null default true,
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
-- O id nasce do nome e não muda ao renomear: `usuario_escopo` aponta para ele.
create unique index torre_nome_unico on torre (lower(nome));

create table n2 (
  id text primary key,
  torre_id text not null references torre(id),
  nome text not null,
  owner text,
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
create unique index n2_nome_unico_na_torre on n2 (torre_id, lower(nome));

create table area (
  id uuid primary key default gen_random_uuid(),
  nome citext not null unique,
  sinonimos text[] not null default '{}',
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);

-- Quem responde por ativos. Não é o usuário: muitos responsáveis nunca entram no
-- portal. `usuario_id` se liga pelo e-mail, e é o que deixa a pessoa aprovar o selo.
create table pessoa (
  id uuid primary key default gen_random_uuid(),
  nome text not null,
  email citext unique,
  usuario_id uuid unique references usuario(id),
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
-- `GET /api/pessoas?q=` procura em qualquer parte do nome ou do e-mail.
create index pessoa_nome_trgm on pessoa using gin (nome gin_trgm_ops);
create index pessoa_email_trgm on pessoa using gin ((email::text) gin_trgm_ops);

comment on column torre.id is 'Nasce do nome e não muda ao renomear: usuario_escopo aponta para ele.';
comment on column torre.ativo is 'Torre inativa fica nos registros, mas não recebe concessão nova.';
comment on column pessoa.usuario_id is 'Ligada pelo e-mail, no cadastro e a cada login. Nula é quem nunca entrou.';

grant select, insert, update on torre, n2, area, pessoa to painel_app;

-- `conceder_acesso` roda como `painel_concessao`, e é ela quem precisa ler as torres.
grant select on torre to painel_concessao;

-- Torre inativa não recebe concessão nova: para quem concede, é como se não existisse.
create or replace function torre_desconhecida(torres text[])
returns text language sql stable set search_path = public as $$
  select t
    from unnest(torres) as t
   where not exists (select 1 from torre where id = t and ativo)
   limit 1;
$$;
