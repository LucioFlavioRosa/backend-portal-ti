-- Inventário de Agentes de IA (etapa IA-1). Um módulo à parte dos ativos: as importações dos
-- exports do Microsoft 365 Copilot e do Copilot Studio, as linhas de cada tipo de arquivo, a
-- governança feita no portal e as visões que as telas leem. O desenho é o de
-- `docs/handoff/inventario-ia/banco/schema.sql` e `visoes.sql`, com as diferenças de
-- `PENDENCIAS.md`: schema `public` com prefixo `ia_` (IA-V1), autor como conta do portal (IA-V14), versão
-- otimista na governança (IA-V6), limites das regras trocáveis pela aplicação (IA-V8) e o registro
-- da importação que nunca se apaga (IA-V9).

-- Perfis (IA-D6): Governança e Administração do inventário, só do superusuário.
alter table papel
  add column governa_agentes_ia boolean not null default false,
  add column importa_agentes_ia boolean not null default false;
update papel set governa_agentes_ia = true, importa_agentes_ia = true where codigo = 'superusuario';

-- Um registro por arquivo enviado. No máximo uma importação ativa por tipo; as telas só leem as
-- ativas. O registro fica para a auditoria e para achar o original no Blob: a retenção apaga as
-- linhas de carga, nunca o registro.
create table ia_importacao (
  id                 uuid primary key default gen_random_uuid(),
  tipo_arquivo       text check (tipo_arquivo in (
                       'inventario_agentes', 'declarativos_agentes', 'declarativos_usuarios',
                       'declarativos_usuarios_agentes', 'usuarios_ativos', 'consumo_ambiente',
                       'consumo_agente', 'consumo_usuario', 'classificacao_base360')),
  nome_arquivo       text not null check (length(nome_arquivo) between 1 and 255),
  blob_caminho       text not null,
  sha256             text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  tamanho_bytes      bigint not null check (tamanho_bytes > 0),
  data_referencia    date not null,
  periodo_inicio     date,
  periodo_fim        date,
  status             text not null default 'recebido' check (status in (
                       'recebido', 'validando', 'aguardando_confirmacao', 'processando',
                       'concluido', 'rejeitado', 'cancelado', 'falhou')),
  motivo_rejeicao    text check (motivo_rejeicao in (
                       'tipo_nao_reconhecido', 'tipo_divergente', 'arquivo_vazio',
                       'muitas_linhas_rejeitadas', 'bloco_json_ausente')),
  mensagem           text,
  ativa              boolean not null default false,
  linhas_lidas       integer check (linhas_lidas >= 0),
  linhas_importadas  integer check (linhas_importadas >= 0),
  linhas_rejeitadas  integer check (linhas_rejeitadas >= 0),
  avisos             jsonb not null default '[]'::jsonb,
  erros              jsonb not null default '[]'::jsonb,
  enviado_por        uuid not null references usuario(id),
  enviado_em         timestamptz not null default now(),
  processado_em      timestamptz,
  constraint ia_importacao_tipo_detectado check (
    tipo_arquivo is not null or status in ('recebido', 'validando', 'rejeitado', 'falhou')),
  constraint ia_importacao_ativa_concluida check (not ativa or status = 'concluido')
);
create unique index ux_ia_importacao_ativa on ia_importacao (tipo_arquivo) where ativa;
create index ix_ia_importacao_tipo_envio on ia_importacao (tipo_arquivo, enviado_em desc);
create index ix_ia_importacao_sha on ia_importacao (sha256);

-- inventario_agentes: um agente do tenant por linha. `instrucoes` é o prompt do agente e nunca
-- sai pela API (IA-D3).
create table ia_agente_inventario (
  importacao_id             uuid not null references ia_importacao(id) on delete cascade,
  title_id                  text not null,
  nome                      text,
  status                    text,
  canais                    text[] not null default '{}',
  criado_em                 timestamptz,
  modificado_em             timestamptz,
  publisher                 text,
  publisher_type            text,
  versao                    text,
  owner_upn                 text,
  descricao                 text,
  plataforma                text,
  creator_id                text,
  creator_upn               text,
  environment_id            text,
  bot_id                    text,
  foundry_resource_id       text,
  tem_custom_actions        boolean not null default false,
  custom_actions            jsonb not null default '[]'::jsonb,
  entra_agent_id            text,
  sensibilidade             text,
  le_sharepoint_onedrive    boolean not null default false,
  itens_sharepoint_onedrive text[] not null default '{}',
  pode_graph_connector      boolean not null default false,
  gera_imagens              boolean not null default false,
  usa_code_interpreter      boolean not null default false,
  tem_arquivos              boolean not null default false,
  arquivos_carregados       text[] not null default '{}',
  instrucoes                text,
  grupos_compartilhados     integer,
  usuarios_compartilhados   integer,
  deployment                text,
  run_time                  numeric,
  riscos                    integer,
  usuarios_ativos           integer,
  total_sessoes             integer,
  taxa_excecao_pct          numeric,
  ultimo_uso                date,
  colunas_extras            jsonb not null default '{}'::jsonb,
  linha_origem              integer,
  primary key (importacao_id, title_id)
);
create index ix_ia_agente_inventario_bot on ia_agente_inventario (importacao_id, bot_id, environment_id);
create index ix_ia_agente_inventario_owner on ia_agente_inventario (importacao_id, owner_upn);

-- Relatórios de agentes declarativos (30 dias).
create table ia_agente_declarativo_uso (
  importacao_id                    uuid not null references ia_importacao(id) on delete cascade,
  agent_id                         text not null,
  nome                             text,
  tipo_criador                     text,
  usuarios_ativos_licenciados      integer not null default 0,
  usuarios_ativos_nao_licenciados  integer not null default 0,
  respostas                        integer not null default 0,
  ultima_atividade                 date,
  primary key (importacao_id, agent_id)
);

create table ia_usuario_declarativo_uso (
  importacao_id     uuid not null references ia_importacao(id) on delete cascade,
  upn               text not null,
  nome_exibicao     text,
  agentes_usados    integer not null default 0,
  respostas         integer not null default 0,
  ultima_atividade  date,
  primary key (importacao_id, upn)
);

create table ia_usuario_agente_declarativo_uso (
  importacao_id     uuid not null references ia_importacao(id) on delete cascade,
  agent_id          text not null,
  nome_agente       text,
  tipo_criador      text,
  upn               text not null,
  respostas         integer not null default 0,
  ultima_atividade  date,
  primary key (importacao_id, agent_id, upn)
);

-- usuarios_ativos: a hora é a local do export, sem fuso.
create table ia_usuario_ativo (
  importacao_id     uuid not null references ia_importacao(id) on delete cascade,
  upn               text not null,
  agentes_usados    integer not null default 0,
  sessoes           integer not null default 0,
  ultima_atividade  timestamp,
  data_corrigida    boolean not null default false,
  primary key (importacao_id, upn)
);

-- Consumo de créditos do Copilot Studio (180 dias). Os três relatórios não fecham entre si:
-- cada tela usa um deles (IA-D13).
create table ia_consumo_ambiente_dia (
  id                     bigint generated always as identity primary key,
  importacao_id          uuid not null references ia_importacao(id) on delete cascade,
  billing_plan_id        text,
  billing_plan_nome      text,
  environment_id         text,
  environment_nome       text,
  tipo_capacidade        text,
  quantidade_contratada  numeric not null default 0,
  consumo_pre_pago       numeric not null default 0,
  consumo_payg           numeric not null default 0,
  data_uso               date not null
);
create index ix_ia_consumo_ambiente_dia on ia_consumo_ambiente_dia (importacao_id, data_uso);

create table ia_consumo_agente (
  id                      bigint generated always as identity primary key,
  importacao_id           uuid not null references ia_importacao(id) on delete cascade,
  linha_origem            integer,
  agent_nome              text,
  agent_id                text not null,
  produto                 text,
  recurso                 text,
  creditos_faturados      numeric not null default 0,
  creditos_nao_faturados  numeric not null default 0,
  canal                   text,
  fontes_conhecimento     text,
  ferramenta              text,
  modelo_llm              text,
  cenario                 text,
  environment_id          text,
  environment_nome        text
);
create index ix_ia_consumo_agente on ia_consumo_agente (importacao_id, agent_id, environment_id);

create table ia_consumo_usuario (
  id                    bigint generated always as identity primary key,
  importacao_id         uuid not null references ia_importacao(id) on delete cascade,
  linha_origem          integer,
  user_id               text,
  user_email            text,
  agent_id              text not null,
  agent_nome            text,
  creditos_faturaveis   numeric not null default 0,
  creditos_usados       numeric not null default 0,
  licenca_m365_copilot  boolean not null default false
);
create index ix_ia_consumo_usuario on ia_consumo_usuario (importacao_id, agent_id);

-- Classificação e recorte do painel Base360.
create table ia_classificacao_agente (
  importacao_id         uuid not null references ia_importacao(id) on delete cascade,
  agent_id_canonico     text not null,
  title_id              text,
  agent_id_consumo      text,
  nome                  text,
  grupo_criterio_c      text,
  motivo_recorte        text,
  camada_tecnologica    text,
  categoria             text,
  categoria_secundaria  text,
  eixo_valor            text,
  confianca_categoria   text,
  confianca_eixo        text,
  justificativa         text,
  primary key (importacao_id, agent_id_canonico)
);
create index ix_ia_classificacao_title on ia_classificacao_agente (importacao_id, title_id);

-- Governança feita no portal. Não depende de importação: a chave é a de `ia_item`, estável entre
-- exports, e o que foi registrado continua valendo depois de um inventário novo.
create table ia_agente_governanca (
  chave_item               text primary key,
  responsavel_email        text,
  responsavel_observacao   text,
  responsavel_definido_por uuid references usuario(id),
  responsavel_definido_em  timestamptz,
  marcado_desativacao      boolean not null default false,
  marcado_por              uuid references usuario(id),
  marcado_em               timestamptz,
  versao                   integer not null default 1,
  atualizado_em            timestamptz not null default now()
);

-- Histórico das ações de governança: só cresce.
create table ia_agente_evento (
  id          bigint generated always as identity primary key,
  chave_item  text not null,
  tipo        text not null check (tipo in ('responsavel_definido', 'revisao_solicitada',
                                            'desativacao_marcada', 'desativacao_desfeita')),
  descricao   text not null,
  autor       uuid not null references usuario(id),
  criado_em   timestamptz not null default now()
);
create index ix_ia_agente_evento on ia_agente_evento (chave_item, criado_em desc);

-- Limites das regras (IA-D12). O padrão é o do pacote; a aplicação troca o valor na transação com
-- `set_config('inventario_ia.<codigo>', valor, true)`, a partir de `app/configuracao.py`.
create function ia_limite(codigo text, padrao numeric) returns numeric
  language sql stable
  set search_path = pg_catalog, pg_temp
  as $$ select coalesce(nullif(current_setting('inventario_ia.' || codigo, true), '')::numeric, padrao) $$;
revoke all on function ia_limite(text, numeric) from public;
grant execute on function ia_limite(text, numeric) to painel_app;

-- Inventário ativo, com a data de referência do export. Sem `instrucoes` (IA-D3): só se sabe se há.
create view ia_inventario_atual as
select a.importacao_id, a.title_id, a.nome, a.status, a.canais, a.criado_em, a.modificado_em,
       a.publisher, a.publisher_type, a.versao, a.owner_upn, a.descricao, a.plataforma,
       a.creator_id, a.creator_upn, a.environment_id, a.bot_id, a.foundry_resource_id,
       a.tem_custom_actions, a.custom_actions, a.entra_agent_id, a.sensibilidade,
       a.le_sharepoint_onedrive, a.itens_sharepoint_onedrive, a.pode_graph_connector,
       a.gera_imagens, a.usa_code_interpreter, a.tem_arquivos, a.arquivos_carregados,
       (a.instrucoes is not null) as tem_instrucoes,
       a.grupos_compartilhados, a.usuarios_compartilhados, a.deployment, a.run_time, a.riscos,
       a.usuarios_ativos, a.total_sessoes, a.taxa_excecao_pct, a.ultimo_uso, a.colunas_extras,
       a.linha_origem, i.data_referencia
from ia_agente_inventario a
join ia_importacao i on i.id = a.importacao_id and i.ativa and i.tipo_arquivo = 'inventario_agentes';

-- Créditos por agente e ambiente (180 dias): o mesmo bot existe em mais de um ambiente.
create view ia_consumo_item as
select c.agent_id,
       coalesce(c.environment_id, '')        as environment_id,
       max(c.environment_nome)               as environment_nome,
       sum(c.creditos_faturados)             as creditos_faturados,
       sum(c.creditos_nao_faturados)         as creditos_nao_faturados,
       bool_or(c.produto = 'Power Automate') as eh_fluxo
from ia_consumo_agente c
join ia_importacao i on i.id = c.importacao_id and i.ativa
group by c.agent_id, coalesce(c.environment_id, '');

-- A lista do inventário: agentes do inventário, itens só do consumo e declarativos fora do
-- inventário, com os alertas e as lacunas de `inventario-ia/05-regras-de-negocio.md`.
create view ia_item as
with ref as (
    select coalesce((select data_referencia from ia_importacao
                     where ativa and tipo_arquivo = 'inventario_agentes'), current_date) as data_ref,
           ia_limite('consumo_alto', 5000)       as consumo_alto,
           ia_limite('dias_parado', 90)::integer as dias_parado
),
inv as (select * from ia_inventario_atual),
cons as (select * from ia_consumo_item),
classe as (
    select k.* from ia_classificacao_agente k
    join ia_importacao i on i.id = k.importacao_id and i.ativa
),
-- Uma classificação por item: duas com o mesmo `title_id` (ou o mesmo id de consumo) repetiriam o
-- item e os créditos dele. Vale a de menor `agent_id_canonico`.
classe_do_inventario as (
    select distinct on (title_id) * from classe where title_id is not null
    order by title_id, agent_id_canonico
),
classe_do_consumo as (
    select distinct on (agent_id_consumo) * from classe
    where title_id is null and agent_id_consumo is not null
    order by agent_id_consumo, agent_id_canonico
),
nomes as (
    select lower(btrim(coalesce(nome, ''))) as nome_norm, count(*) as qtd
    from inv where publisher_type = 'Shared' group by 1
),
do_inventario as (
    select a.title_id                                              as chave_item,
           'Agente'::text                                          as tipo,
           case when a.publisher_type = 'Shared' then 'tenant' else 'catalogo' end as origem,
           a.title_id, a.bot_id, a.nome,
           coalesce(a.plataforma, 'Catálogo')                      as plataforma,
           a.status, a.publisher, a.publisher_type,
           coalesce(g.responsavel_email, a.owner_upn)              as responsavel_email,
           case when g.responsavel_email is not null then 'portal'
                when a.owner_upn is not null then 'inventario' end as responsavel_origem,
           a.criado_em, a.modificado_em, a.ultimo_uso,
           coalesce(a.usuarios_ativos, 0)                          as usuarios_ativos,
           coalesce(a.total_sessoes, 0)                            as total_sessoes,
           coalesce(c.creditos_faturados, 0)                       as creditos_faturados,
           coalesce(c.creditos_nao_faturados, 0)                   as creditos_nao_faturados,
           a.environment_id, c.environment_nome,
           a.descricao, a.tem_instrucoes,
           a.le_sharepoint_onedrive,
           cardinality(a.itens_sharepoint_onedrive)                as qtd_itens_sharepoint,
           a.usa_code_interpreter, a.gera_imagens,
           cardinality(a.arquivos_carregados)                      as qtd_arquivos,
           a.tem_arquivos, a.tem_custom_actions, a.custom_actions, a.canais,
           a.usuarios_compartilhados, a.sensibilidade,
           k.categoria, k.eixo_valor, k.confianca_categoria,
           case when k.grupo_criterio_c ilike '%confirmado%' then 'confirmado'
                when k.grupo_criterio_c is not null then 'recortado'
                -- sem classificação carregada: a regra simplificada do critério C
                when a.publisher_type = 'Shared' and (a.creator_upn is not null or a.creator_id is not null) then 'confirmado'
                else 'recortado' end                               as recorte,
           coalesce(n.qtd, 0) > 1                                  as nome_repetido,
           coalesce(g.marcado_desativacao, false)                  as marcado_desativacao
    from inv a
    left join cons c on c.agent_id = a.bot_id and c.environment_id = coalesce(a.environment_id, '')
    left join classe_do_inventario k on k.title_id = a.title_id
    left join nomes n on a.publisher_type = 'Shared' and n.nome_norm = lower(btrim(coalesce(a.nome, '')))
    left join ia_agente_governanca g on g.chave_item = a.title_id
),
ids_consumo as (
    select c.agent_id from ia_consumo_agente c
    join ia_importacao i on i.id = c.importacao_id and i.ativa
    union
    select u.agent_id from ia_consumo_usuario u
    join ia_importacao i on i.id = u.importacao_id and i.ativa
),
soma_consumo as (
    select c.agent_id,
           sum(c.creditos_faturados)     as creditos_faturados,
           sum(c.creditos_nao_faturados) as creditos_nao_faturados,
           bool_or(c.eh_fluxo)           as eh_fluxo,
           (array_agg(nullif(c.environment_id, '') order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as environment_id,
           (array_agg(c.environment_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1]           as environment_nome
    from cons c group by c.agent_id
),
nome_consumo as (
    select distinct on (x.agent_id) x.agent_id, x.agent_nome
    from (
        select c.agent_id, c.agent_nome, sum(c.creditos_faturados + c.creditos_nao_faturados) as creditos
        from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
        group by c.agent_id, c.agent_nome
        union all
        select u.agent_id, u.agent_nome, 0
        from ia_consumo_usuario u join ia_importacao i on i.id = u.importacao_id and i.ativa
        group by u.agent_id, u.agent_nome
    ) x
    order by x.agent_id, x.creditos desc, x.agent_nome
),
usuario_consumo as (
    select u.agent_id,
           count(distinct u.user_id) as usuarios,
           (array_agg(u.user_email order by u.creditos_usados desc) filter (where u.user_email is not null))[1] as principal_email
    from ia_consumo_usuario u join ia_importacao i on i.id = u.importacao_id and i.ativa
    group by u.agent_id
),
fora_consumo as (
    select 'C_' || d.agent_id                                      as chave_item,
           case when s.eh_fluxo then 'Fluxo' else 'Agente' end     as tipo,
           'fora_inventario'::text                                 as origem,
           null::text as title_id, d.agent_id as bot_id, nc.agent_nome as nome,
           case when s.eh_fluxo then 'Power Automate' else 'Copilot Studio' end as plataforma,
           'Sem cadastro'::text as status, null::text as publisher, null::text as publisher_type,
           coalesce(g.responsavel_email, uc.principal_email)       as responsavel_email,
           case when g.responsavel_email is not null then 'portal'
                when uc.principal_email is not null then 'consumo' end as responsavel_origem,
           null::timestamptz as criado_em, null::timestamptz as modificado_em, null::date as ultimo_uso,
           coalesce(uc.usuarios, 0)::int as usuarios_ativos, 0 as total_sessoes,
           coalesce(s.creditos_faturados, 0) as creditos_faturados, coalesce(s.creditos_nao_faturados, 0) as creditos_nao_faturados,
           s.environment_id, s.environment_nome,
           null::text as descricao, false as tem_instrucoes, false as le_sharepoint_onedrive, 0 as qtd_itens_sharepoint,
           false as usa_code_interpreter, false as gera_imagens, 0 as qtd_arquivos, false as tem_arquivos,
           false as tem_custom_actions, '[]'::jsonb as custom_actions, '{}'::text[] as canais,
           null::int as usuarios_compartilhados, null::text as sensibilidade,
           k.categoria, k.eixo_valor, k.confianca_categoria,
           'recortado'::text as recorte, false as nome_repetido,
           coalesce(g.marcado_desativacao, false) as marcado_desativacao
    from ids_consumo d
    left join soma_consumo s on s.agent_id = d.agent_id
    left join nome_consumo nc on nc.agent_id = d.agent_id
    left join usuario_consumo uc on uc.agent_id = d.agent_id
    left join classe_do_consumo k on k.agent_id_consumo = d.agent_id
    left join ia_agente_governanca g on g.chave_item = 'C_' || d.agent_id
    where not exists (select 1 from inv a where a.bot_id = d.agent_id)
),
fora_declarativo as (
    select d.agent_id as chave_item, 'Agente'::text as tipo, 'fora_inventario'::text as origem,
           null::text as title_id, null::text as bot_id, d.nome,
           'Agent Builder in Microsoft 365 Copilot'::text as plataforma,
           'Sem cadastro'::text as status, null::text as publisher, null::text as publisher_type,
           g.responsavel_email,
           case when g.responsavel_email is not null then 'portal' end as responsavel_origem,
           null::timestamptz as criado_em, null::timestamptz as modificado_em, d.ultima_atividade as ultimo_uso,
           d.usuarios_ativos_licenciados + d.usuarios_ativos_nao_licenciados as usuarios_ativos, 0 as total_sessoes,
           0::numeric as creditos_faturados, 0::numeric as creditos_nao_faturados,
           null::text as environment_id, null::text as environment_nome,
           null::text as descricao, false as tem_instrucoes, false as le_sharepoint_onedrive, 0 as qtd_itens_sharepoint,
           false as usa_code_interpreter, false as gera_imagens, 0 as qtd_arquivos, false as tem_arquivos,
           false as tem_custom_actions, '[]'::jsonb as custom_actions, '{}'::text[] as canais,
           null::int as usuarios_compartilhados, null::text as sensibilidade,
           null::text as categoria, null::text as eixo_valor, null::text as confianca_categoria,
           'recortado'::text as recorte, false as nome_repetido,
           coalesce(g.marcado_desativacao, false) as marcado_desativacao
    from ia_agente_declarativo_uso d
    join ia_importacao i on i.id = d.importacao_id and i.ativa
    left join ia_agente_governanca g on g.chave_item = d.agent_id
    where not exists (select 1 from inv a where a.title_id = d.agent_id)
),
todos as (
    select * from do_inventario
    union all select * from fora_consumo
    union all select * from fora_declarativo
)
select t.*,
       r.data_ref,
       nullif(split_part(t.responsavel_email, '@', 2), '')                          as empresa,
       (t.responsavel_email is not null)                                            as tem_dono,
       (r.data_ref - t.ultimo_uso)                                                  as dias_sem_uso,
       (t.origem = 'tenant' and t.responsavel_email is null)                        as al_sem_dono,
       (t.origem = 'tenant' and coalesce(t.le_sharepoint_onedrive, false) and t.responsavel_email is null) as al_sp_sem_dono,
       (t.creditos_faturados > r.consumo_alto)                                      as al_consumo_alto,
       (t.origem = 'tenant' and t.ultimo_uso is null)                               as al_sem_uso,
       (t.origem = 'tenant' and t.ultimo_uso is not null and t.ultimo_uso < r.data_ref - r.dias_parado) as al_parado_90d,
       (t.origem = 'fora_inventario')                                               as al_fora_inventario,
       (t.origem = 'tenant' and t.descricao is null)                                as al_sem_descricao,
       t.marcado_desativacao                                                        as al_desativacao,
       (t.origem = 'tenant' and t.sensibilidade is null)                            as la_sem_sensibilidade,
       (t.origem = 'tenant' and t.ultimo_uso is null and t.criado_em is not null
            and t.criado_em <= (r.data_ref::timestamp at time zone 'UTC') - interval '91 days') as la_sem_uso_antigo,
       (t.origem = 'tenant' and t.nome_repetido)                                    as la_nome_repetido,
       (t.origem = 'tenant' and not t.tem_instrucoes)                               as la_sem_instrucoes
from todos t cross join ref r;

-- Direitos (IA-D3, IA-V9). Leitura de tudo. As linhas de carga entram e saem (carga que falhou,
-- importação rejeitada ou cancelada, retenção). Do registro da importação só muda o estado: o
-- arquivo, o hash e quem enviou ficam como entraram. A governança muda, mas não se apaga nem troca
-- de chave, e o histórico dela só cresce.
grant select on ia_importacao, ia_agente_inventario, ia_agente_declarativo_uso,
  ia_usuario_declarativo_uso, ia_usuario_agente_declarativo_uso, ia_usuario_ativo,
  ia_consumo_ambiente_dia, ia_consumo_agente, ia_consumo_usuario, ia_classificacao_agente,
  ia_agente_governanca, ia_agente_evento, ia_inventario_atual, ia_consumo_item, ia_item
  to painel_app;
grant insert on ia_importacao, ia_agente_governanca to painel_app;
grant update (tipo_arquivo, periodo_inicio, periodo_fim, status, motivo_rejeicao, mensagem, ativa,
  linhas_lidas, linhas_importadas, linhas_rejeitadas, avisos, erros, processado_em)
  on ia_importacao to painel_app;
grant update (responsavel_email, responsavel_observacao, responsavel_definido_por,
  responsavel_definido_em, marcado_desativacao, marcado_por, marcado_em, versao, atualizado_em)
  on ia_agente_governanca to painel_app;
grant insert, delete on ia_agente_inventario, ia_agente_declarativo_uso,
  ia_usuario_declarativo_uso, ia_usuario_agente_declarativo_uso, ia_usuario_ativo,
  ia_consumo_ambiente_dia, ia_consumo_agente, ia_consumo_usuario, ia_classificacao_agente
  to painel_app;
grant insert on ia_agente_evento to painel_app;
grant usage on sequence ia_consumo_ambiente_dia_id_seq, ia_consumo_agente_id_seq,
  ia_consumo_usuario_id_seq, ia_agente_evento_id_seq to painel_app;
