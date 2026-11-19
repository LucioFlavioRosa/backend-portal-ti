-- Varreduras na plataforma, V1: os nomes pelos quais o ativo aparece nas ferramentas (Azure,
-- Entra ID, Databricks, Illumio). Opcional: não entra em completude, pendência, divergência,
-- selo nem Avaliação. Só quem tem `mantem_identificadores` vê e edita.
-- Sem gatilho de auditoria em `ativo_identificador`: ele gravaria o valor no histórico, que
-- quem só lê o inventário também vê. Adicionar e remover entram em `ativo_evento`, sem o valor.

create table tipo_de_identificador (
  codigo text primary key,
  rotulo text not null,
  formato text not null,          -- regex conferida no domínio
  exemplo text not null,
  ordem int not null
);

insert into tipo_de_identificador (codigo, rotulo, formato, exemplo, ordem) values
  ('azure_grupo_de_recursos', 'Azure · grupo de recursos', '^[-\w._()]{1,90}$',
   'rg-analytics-bi-prd', 1),
  ('azure_tag_aplicacao', 'Azure · valor da tag de aplicação', '^.{1,256}$', 'SCAE', 2),
  ('entra_app_id', 'Entra ID · ID do aplicativo (appId)',
   '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
   '7f257308-e006-4eaf-8fc6-f40b40cfb18c', 3),
  ('databricks_catalogo', 'Databricks · catálogo', '^[a-z0-9_]{1,255}$', 'aegea_projuris', 4),
  ('databricks_schema', 'Databricks · catálogo.schema', '^[a-z0-9_]+\.[a-z0-9_]+$',
   'comercial.bronze_scae', 5),
  ('illumio_rotulo_app', 'Illumio · rótulo de aplicação', '^.{1,255}$', 'AEAGEA-PRD-DBW-BI', 6),
  ('outro', 'Outro', '^.{1,300}$', '—', 7);

create table ativo_identificador (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  tipo text not null references tipo_de_identificador(codigo),
  valor text not null check (length(trim(valor)) > 0),
  valor_normalizado text not null,   -- trim + minúsculas
  observacao text,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  unique (ativo_id, tipo, valor_normalizado)
);
create index ativo_identificador_busca on ativo_identificador (tipo, valor_normalizado);

-- Remover é a correção (não há PATCH): o identificador é um apontamento, não um fato da ficha.
grant select on tipo_de_identificador to painel_app;
grant select, insert, delete on ativo_identificador to painel_app;

-- A bandeira vale sem recorte de torre. Quem decide é ela, não o nome do papel.
alter table papel add column mantem_identificadores boolean not null default false;
update papel set mantem_identificadores = true where codigo in ('arquitetura', 'plataforma');