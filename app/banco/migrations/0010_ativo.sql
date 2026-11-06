-- O inventário. Nasce vazio; só `camada_da_ficha`, que é estrutura do modelo, traz linhas.

create table camada_da_ficha (
  numero smallint primary key check (numero between 2 and 5),
  secao text not null unique,
  titulo text not null,
  quem_responde text not null,
  por_que text not null
);
insert into camada_da_ficha (numero, secao, titulo, quem_responde, por_que) values
  (2, 'dep', 'Dependências', 'Responsável técnico',
   'Mostra o que é afetado quando este sistema para. É a base da simulação de parada.'),
  (3, 'donos', 'Responsáveis e contrato', 'Responsável técnico + gestor do contrato',
   'Garante que sempre haja alguém para acionar e que nenhuma renovação de contrato pegue a Aegea de surpresa.'),
  (4, 'impacto', 'Impactos e continuidade', 'Responsável técnico + responsável de negócio',
   'Define a prioridade de atendimento e o que fazer se ele parar.'),
  (5, 'dados', 'Dados e segurança', 'Responsável técnico + Segurança da Informação',
   'Verifica a proteção de dados pessoais (LGPD) e quem consegue acessar o sistema.');

create table ativo (
  id uuid primary key default gen_random_uuid(),
  codigo text not null unique,
  nome text not null check (length(nome) between 2 and 200),
  nome_normalizado text not null,
  instancia_propria boolean not null default false,
  descricao text not null check (length(descricao) >= 5),
  tipo text not null default 'sistema',
  situacao text not null references situacao_ativo(codigo),
  torre_id text references torre(id),
  n2_id text references n2(id),
  responsavel_tecnico_id uuid references pessoa(id),
  responsavel_negocio_id uuid references pessoa(id),
  cmdb_codigo text,
  criticidade text references criticidade(codigo),
  criticidade_origem text,
  tolerancia text references tolerancia_parada(codigo),
  tolerancia_origem text,
  camada_arquitetura text references camada_arquitetura(codigo),
  hospedagem_confirmada boolean not null default false,
  funcoes_confirmadas boolean not null default false,
  natureza text references natureza(codigo),
  natureza_confirmada boolean not null default false,
  pai_id uuid references ativo(id),
  subtipo_extensao text check (subtipo_extensao in ('terceiro', 'aegea')),
  parte_de_id uuid references ativo(id),
  produto_digital boolean not null default false,
  respostas_do_registro jsonb not null default '{}',
  modelo_gestao text references modelo_gestao(codigo),
  gestao_confirmada boolean not null default false,
  profundidade text references profundidade(codigo),
  classificacao_origem text check (classificacao_origem in ('registro', 'carga', 'fila', 'reclassificada')),
  respostas_q2 jsonb not null default '{}',
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now(),
  constraint pai_so_para_modulo_e_extensao check (pai_id is null or natureza in ('modulo', 'extensao')),
  constraint subtipo_so_para_extensao check (subtipo_extensao is null or natureza = 'extensao')
);
comment on column ativo.codigo is 'Slug estável, gerado do nome uma vez. Não muda ao renomear.';
comment on column ativo.nome_normalizado is 'Preenchido pela aplicação com a regra única do domínio: unaccent não está liberada na infra.';
comment on column ativo.natureza is 'Só o registro, a fila e a reclassificação aprovada escrevem aqui.';
comment on column ativo.respostas_do_registro is 'campo, dentro, pai, quemDentro, uso, quem, fornecedor e produto, como a pessoa respondeu.';
comment on column ativo.respostas_q2 is 'O questionário legado, só leitura. Vazio enquanto não houver carga.';
-- É ele que impede o nome duplicado também sob concorrência.
create unique index ativo_nome_unico on ativo (nome_normalizado);
create index ativo_nome_trgm on ativo using gin (nome gin_trgm_ops);
create index ativo_fila on ativo (situacao) where natureza is null or modelo_gestao is null;
create index ativo_torre on ativo (torre_id);
create index ativo_pai on ativo (pai_id);

create table ativo_area (
  ativo_id uuid not null references ativo(id) on delete cascade,
  area_id uuid not null references area(id),
  principal boolean not null default false,
  primary key (ativo_id, area_id)
);
create index ativo_area_area on ativo_area (area_id);

create table ativo_hospedagem (
  ativo_id uuid not null references ativo(id) on delete cascade,
  hospedagem text not null references hospedagem(codigo),
  primary key (ativo_id, hospedagem)
);

create table ativo_funcao (
  ativo_id uuid not null references ativo(id) on delete cascade,
  funcao_id text not null references funcao(id),
  primary key (ativo_id, funcao_id)
);
create index ativo_funcao_funcao on ativo_funcao (funcao_id);

create table triagem (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  respostas text[] not null check (array_length(respostas, 1) = 4),
  origens text[] not null check (array_length(origens, 1) = 4),
  profundidade text not null references profundidade(codigo),
  respondida_por uuid references usuario(id),
  respondida_em timestamptz not null default now(),
  vigente boolean not null default true
);
comment on column triagem.vigente is 'Triagem nova não sobrescreve: a anterior deixa de ser vigente e fica no histórico.';
create unique index triagem_uma_vigente on triagem (ativo_id) where vigente;

grant select on camada_da_ficha to painel_app;
grant select, insert, update on ativo, triagem to painel_app;
grant select, insert, update, delete on ativo_area, ativo_hospedagem, ativo_funcao to painel_app;
