-- Inventário de Agentes de IA · modelo de dados (PostgreSQL 13+)
-- Tabelas de carga (uma por tipo de arquivo), controle de importações e dados de governança.
-- Testado com os exports reais de 24/11/2026. O nome do schema e as convenções de migration
-- devem seguir o que o portal já usa; aqui o schema se chama inv_ia.

create schema if not exists inv_ia;

-- ---------------------------------------------------------------------------------------------
-- Controle: um registro por arquivo enviado. Só uma importação ativa por tipo de arquivo.
-- ---------------------------------------------------------------------------------------------
create table inv_ia.importacao (
    id                 uuid primary key default gen_random_uuid(),
    tipo_arquivo       text check (tipo_arquivo in (       -- nulo até a detecção; fica nulo se o arquivo não for reconhecido
                           'inventario_agentes', 'declarativos_agentes', 'declarativos_usuarios',
                           'declarativos_usuarios_agentes', 'usuarios_ativos', 'consumo_ambiente',
                           'consumo_agente', 'consumo_usuario', 'classificacao_base360')),
    nome_arquivo       text not null,
    blob_caminho       text not null,               -- caminho do original no blob storage
    sha256             char(64) not null,           -- detecta reenvio do mesmo arquivo
    tamanho_bytes      bigint not null,
    data_referencia    date not null,               -- dia em que o export foi tirado
    periodo_inicio     date,                        -- menor e maior data encontradas no conteúdo
    periodo_fim        date,
    status             text not null default 'recebido' check (status in (
                           'recebido', 'validando', 'aguardando_confirmacao', 'processando',
                           'concluido', 'rejeitado', 'cancelado', 'falhou')),
    motivo_rejeicao    text check (motivo_rejeicao in (
                           'tipo_nao_reconhecido', 'tipo_divergente', 'arquivo_vazio',
                           'muitas_linhas_rejeitadas', 'bloco_json_ausente')),
    mensagem           text,                        -- explicação do estado atual, pronta para exibir
    ativa              boolean not null default false,
    linhas_lidas       integer,
    linhas_importadas  integer,
    linhas_rejeitadas  integer,
    avisos             jsonb not null default '[]'::jsonb,   -- [{codigo, mensagem, linhas, exige_confirmacao}]
    erros              jsonb not null default '[]'::jsonb,   -- [{linha, motivo}] (amostra)
    enviado_por        text not null,
    enviado_em         timestamptz not null default now(),
    processado_em      timestamptz,
    constraint ck_importacao_tipo_detectado check (
        tipo_arquivo is not null or status in ('recebido', 'validando', 'rejeitado', 'falhou')),
    constraint ck_importacao_ativa_concluida check (not ativa or status = 'concluido')
);
create unique index ux_importacao_ativa on inv_ia.importacao (tipo_arquivo) where ativa;
create index ix_importacao_tipo_envio on inv_ia.importacao (tipo_arquivo, enviado_em desc);
create index ix_importacao_sha on inv_ia.importacao (sha256);

-- ---------------------------------------------------------------------------------------------
-- inventario_agentes  (Agents_*.csv) · 1 linha por agente do tenant
-- ---------------------------------------------------------------------------------------------
create table inv_ia.agente_inventario (
    importacao_id             uuid not null references inv_ia.importacao (id) on delete cascade,
    title_id                  text not null,        -- chave do inventário (T_…, P_…, SP…)
    nome                      text,
    status                    text,                 -- Available | Draft | Not activated
    canais                    text[] not null default '{}',
    criado_em                 timestamptz,
    modificado_em             timestamptz,
    publisher                 text,
    publisher_type            text,                 -- Shared | FirstParty | ThirdParty | LOB
    versao                    text,
    owner_upn                 text,                 -- minúsculas
    descricao                 text,
    plataforma                text,                 -- nulo para agentes de catálogo
    creator_id                text,                 -- GUID em minúsculas; GUID nulo vira NULL
    creator_upn               text,
    environment_id            text,                 -- minúsculas ('default-…' vem com caixa mista)
    bot_id                    text,                 -- GUID em minúsculas; liga ao consumo
    foundry_resource_id       text,
    tem_custom_actions        boolean not null default false,
    custom_actions            jsonb not null default '[]'::jsonb,   -- [{name, description}]
    entra_agent_id            text,
    sensibilidade             text,
    le_sharepoint_onedrive    boolean not null default false,
    itens_sharepoint_onedrive text[] not null default '{}',
    pode_graph_connector      boolean not null default false,
    gera_imagens              boolean not null default false,
    usa_code_interpreter      boolean not null default false,
    tem_arquivos              boolean not null default false,
    arquivos_carregados       text[] not null default '{}',
    instrucoes                text,                 -- prompt do agente: conteúdo sensível
    grupos_compartilhados     integer,
    usuarios_compartilhados   integer,
    deployment                text,
    run_time                  numeric,
    riscos                    integer,
    usuarios_ativos           integer,
    total_sessoes             integer,
    taxa_excecao_pct          numeric,
    ultimo_uso                date,
    colunas_extras            jsonb not null default '{}'::jsonb,   -- colunas hoje sempre vazias
    linha_origem              integer,
    primary key (importacao_id, title_id)
);
create index ix_agente_inv_bot on inv_ia.agente_inventario (importacao_id, bot_id, environment_id);
create index ix_agente_inv_owner on inv_ia.agente_inventario (importacao_id, owner_upn);

-- ---------------------------------------------------------------------------------------------
-- Relatórios de agentes declarativos (30 dias)
-- ---------------------------------------------------------------------------------------------
create table inv_ia.agente_declarativo_uso (
    importacao_id                    uuid not null references inv_ia.importacao (id) on delete cascade,
    agent_id                         text not null,   -- mesmo formato do title_id do inventário
    nome                             text,
    tipo_criador                     text,
    usuarios_ativos_licenciados      integer not null default 0,
    usuarios_ativos_nao_licenciados  integer not null default 0,
    respostas                        integer not null default 0,
    ultima_atividade                 date,
    primary key (importacao_id, agent_id)
);

create table inv_ia.usuario_declarativo_uso (
    importacao_id     uuid not null references inv_ia.importacao (id) on delete cascade,
    upn               text not null,
    nome_exibicao     text,
    agentes_usados    integer not null default 0,
    respostas         integer not null default 0,
    ultima_atividade  date,
    primary key (importacao_id, upn)
);

create table inv_ia.usuario_agente_declarativo_uso (
    importacao_id     uuid not null references inv_ia.importacao (id) on delete cascade,
    agent_id          text not null,
    nome_agente       text,
    tipo_criador      text,
    upn               text not null,
    respostas         integer not null default 0,
    ultima_atividade  date,
    primary key (importacao_id, agent_id, upn)
);

-- ---------------------------------------------------------------------------------------------
-- usuarios_ativos (active_users_*.csv)
-- ---------------------------------------------------------------------------------------------
create table inv_ia.usuario_ativo (
    importacao_id     uuid not null references inv_ia.importacao (id) on delete cascade,
    upn               text not null,
    agentes_usados    integer not null default 0,
    sessoes           integer not null default 0,
    ultima_atividade  timestamp,                    -- horário local do export, sem fuso
    data_corrigida    boolean not null default false,
    primary key (importacao_id, upn)
);

-- ---------------------------------------------------------------------------------------------
-- Consumo de créditos do Copilot Studio (180 dias)
-- ---------------------------------------------------------------------------------------------
create table inv_ia.consumo_ambiente_dia (
    id                     bigint generated always as identity primary key,
    importacao_id          uuid not null references inv_ia.importacao (id) on delete cascade,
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
create index ix_consumo_amb_dia on inv_ia.consumo_ambiente_dia (importacao_id, data_uso);

create table inv_ia.consumo_agente (
    id                      bigint generated always as identity primary key,
    importacao_id           uuid not null references inv_ia.importacao (id) on delete cascade,
    linha_origem            integer,
    agent_nome              text,
    agent_id                text not null,          -- GUID em minúsculas; igual ao bot_id do inventário
    produto                 text,                   -- Copilot Studio | Power Automate
    recurso                 text,                   -- AI Feature/Billable Feature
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
create index ix_consumo_agente on inv_ia.consumo_agente (importacao_id, agent_id, environment_id);

create table inv_ia.consumo_usuario (
    id                    bigint generated always as identity primary key,
    importacao_id         uuid not null references inv_ia.importacao (id) on delete cascade,
    linha_origem          integer,
    user_id               text,                     -- nulo quando o consumo não tem usuário atribuído
    user_email            text,
    agent_id              text not null,
    agent_nome            text,
    creditos_faturaveis   numeric not null default 0,
    creditos_usados       numeric not null default 0,
    licenca_m365_copilot  boolean not null default false
);
create index ix_consumo_usuario on inv_ia.consumo_usuario (importacao_id, agent_id);

-- ---------------------------------------------------------------------------------------------
-- Classificação e recorte vindos do painel Base360 (HTML)
-- ---------------------------------------------------------------------------------------------
create table inv_ia.classificacao_agente (
    importacao_id         uuid not null references inv_ia.importacao (id) on delete cascade,
    agent_id_canonico     text not null,
    title_id              text,                     -- liga ao inventário
    agent_id_consumo      text,                     -- liga ao consumo, quando o agente não está no inventário
    nome                  text,
    grupo_criterio_c      text,                     -- texto original do Base360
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
create index ix_classificacao_title on inv_ia.classificacao_agente (importacao_id, title_id);

-- ---------------------------------------------------------------------------------------------
-- Governança: dados criados no portal. Não são apagados nem substituídos por novas importações.
-- A chave é a mesma da visão vw_item (title_id do inventário ou 'C_' + agent_id do consumo).
-- ---------------------------------------------------------------------------------------------
create table inv_ia.agente_governanca (
    chave_item               text primary key,
    responsavel_email        text,
    responsavel_observacao   text,
    responsavel_definido_por text,
    responsavel_definido_em  timestamptz,
    marcado_desativacao      boolean not null default false,
    marcado_por              text,
    marcado_em               timestamptz,
    atualizado_em            timestamptz not null default now()
);

create table inv_ia.agente_evento (
    id          bigint generated always as identity primary key,
    chave_item  text not null,
    tipo        text not null check (tipo in ('responsavel_definido', 'revisao_solicitada',
                                              'desativacao_marcada', 'desativacao_desfeita')),
    descricao   text not null,
    autor       text not null,
    criado_em   timestamptz not null default now()
);
create index ix_agente_evento on inv_ia.agente_evento (chave_item, criado_em desc);
