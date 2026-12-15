-- Quem entra, o que pode e em quais torres escreve. A autenticação é só SSO.
--
-- SEM EXTENSÃO NENHUMA. O Postgres da Aegea só deixa criar extensão liberada no servidor
-- (`azure.extensions`), e a identidade do back não tem como liberar. `gen_random_uuid()` é
-- nativo desde o 13; o "ignora maiúsculas" do e-mail e dos nomes é índice único em
-- `lower(...)`, com a consulta comparando em minúsculas.

-- Uma coluna por bandeira: papel novo é um insert, e o padrão é não poder nada.
create table papel (
  id                            smallserial primary key,
  codigo                        text        not null unique,
  nome                          text        not null,
  le_inventario                 boolean     not null default false,
  registra_ativo                boolean     not null default false,
  edita_ficha_propria           boolean     not null default false,
  edita_ficha_da_torre          boolean     not null default false,
  edita_qualquer_ficha          boolean     not null default false,
  define_responsaveis           boolean     not null default false,
  classifica_fila               boolean     not null default false,
  decide_reclassificacao        boolean     not null default false,
  aprova_selo_de_qualquer_ficha boolean     not null default false,
  cadastra_tecnologia           boolean     not null default false,
  define_radar                  boolean     not null default false,
  aceita_excecao                boolean     not null default false,
  resolve_divergencia           boolean     not null default false,
  administra_acessos            boolean     not null default false,
  administra_dicionarios        boolean     not null default false,
  ativo                         boolean     not null default true,
  criado_em                     timestamptz not null default now()
);

create table usuario (
  id                  uuid        primary key default gen_random_uuid(),
  -- O `oid` do Entra ID identifica a pessoa; o e-mail pode mudar.
  entra_object_id     text        not null unique,
  email               text        not null,
  nome                text        not null,
  ativo               boolean     not null default true,
  provisionado_em     timestamptz not null default now(),
  ultimo_acesso_em    timestamptz,
  papel_id            smallint    references papel(id),
  acesso_irrestrito   boolean     not null default false,
  externo             boolean     not null default false,
  acesso_expira_em    date,
  papel_concedido_por uuid        references usuario(id),
  -- Também é a versão usada para detectar concessão concorrente.
  papel_concedido_em  timestamptz,
  constraint externo_tem_prazo check (not externo or acesso_expira_em is not null)
);
create index idx_usuario_papel on usuario (papel_id);
-- O Entra ID pode devolver o e-mail com outra caixa: único sem distinguir maiúsculas.
create unique index usuario_email_unico on usuario (lower(email));

comment on column usuario.acesso_irrestrito is
  'Falso e sem linha em usuario_escopo não alcança nenhuma torre.';

-- Restringe a escrita. O valor vira chave de `torre` na conferência de `conceder_acesso`.
create table usuario_escopo (
  usuario_id   uuid        not null references usuario(id) on delete cascade,
  dimensao     text        not null check (dimensao = 'torre'),
  valor        text        not null,
  concedido_em timestamptz not null default now(),
  primary key (usuario_id, dimensao, valor)
);

-- Toda tentativa de login. Só cresce, e a aplicação não altera.
create table acesso_log (
  id            bigserial   primary key,
  usuario_id    uuid        references usuario(id),
  email_tentado text,
  ocorrido_em   timestamptz not null default now(),
  ip            inet,
  resultado     text        not null check (resultado in (
                  'sucesso', 'negado_sem_papel', 'negado_vencido',
                  'negado_no_provedor', 'negado_inativo'))
);
create index acesso_log_ocorrido_em_idx on acesso_log (ocorrido_em desc);
create index idx_acesso_log_resultado on acesso_log (resultado, ocorrido_em desc);
create index idx_acesso_log_usuario on acesso_log (usuario_id, ocorrido_em desc);
