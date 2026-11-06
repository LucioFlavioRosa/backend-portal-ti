-- O catálogo de tecnologias. Nasce vazio.

create table tecnologia (
  id uuid primary key default gen_random_uuid(),
  tipo text not null references tipo_tecnologia(codigo),
  fabricante text,
  produto text not null,
  versao text not null,
  chave_normalizada text not null unique,
  fim_suporte_padrao date,
  fim_suporte_estendido date,
  fonte_da_data text not null check (length(trim(fonte_da_data)) > 0),
  radar text references radar(codigo),
  radar_fonte text,
  radar_decidido_em timestamptz,
  ativa boolean not null default true,
  versao_registro int not null default 1,
  cadastrada_por uuid references usuario(id),
  cadastrada_em timestamptz not null default now(),
  constraint estendido_depois_do_padrao check (
    fim_suporte_estendido is null or fim_suporte_padrao is null
    or fim_suporte_estendido >= fim_suporte_padrao
  )
);
comment on column tecnologia.versao_registro is 'A versão otimista. `versao` é a versão do software.';
comment on column tecnologia.radar_decidido_em is 'Nulo em proposta: só a decisão da Arquitetura barra ativo novo.';

create table ativo_tecnologia (
  ativo_id uuid not null references ativo(id),
  tecnologia_id uuid not null references tecnologia(id),
  origem text not null check (origem in ('pessoa', 'proposta', 'exemplo', 'carga')),
  ligada_por uuid references usuario(id),
  ligada_em timestamptz not null default now(),
  primary key (ativo_id, tecnologia_id)
);
create index ativo_tecnologia_tecnologia on ativo_tecnologia (tecnologia_id);

create table excecao_de_tecnologia (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  tecnologia_id uuid not null references tecnologia(id),
  valida_ate date not null,
  justificativa text not null check (length(trim(justificativa)) >= 10),
  aceita_por uuid not null references usuario(id),
  aceita_em timestamptz not null default now(),
  revogada_em timestamptz
);
create index excecao_ativo on excecao_de_tecnologia (ativo_id, tecnologia_id);
create index excecao_tecnologia on excecao_de_tecnologia (tecnologia_id);

grant select, insert, update on tecnologia, excecao_de_tecnologia to painel_app;
grant select, insert, update, delete on ativo_tecnologia to painel_app;

create trigger auditar_ativo_tecnologia
  after insert or update or delete on ativo_tecnologia
  for each row execute function registrar_alteracao();
create trigger auditar_excecao_de_tecnologia
  after insert or update or delete on excecao_de_tecnologia
  for each row execute function registrar_alteracao();
