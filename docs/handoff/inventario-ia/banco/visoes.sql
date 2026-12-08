-- Inventário de Agentes de IA · visões de leitura
-- Tudo o que as telas mostram sai das importações ATIVAS. A visão vw_item é a lista do inventário:
-- agentes do inventário + itens que só aparecem nos relatórios de consumo ou de uso (fora do inventário).

-- Inventário atual, com a data de referência do export.
create or replace view inv_ia.vw_inventario_atual as
select a.*, i.data_referencia
from inv_ia.agente_inventario a
join inv_ia.importacao i on i.id = a.importacao_id and i.ativa and i.tipo_arquivo = 'inventario_agentes';

-- Créditos por agente e ambiente (180 dias).
create or replace view inv_ia.vw_consumo_item as
select c.agent_id,
       coalesce(c.environment_id, '')        as environment_id,
       max(c.environment_nome)               as environment_nome,
       sum(c.creditos_faturados)             as creditos_faturados,
       sum(c.creditos_nao_faturados)         as creditos_nao_faturados,
       bool_or(c.produto = 'Power Automate') as eh_fluxo
from inv_ia.consumo_agente c
join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
group by c.agent_id, coalesce(c.environment_id, '');

create or replace view inv_ia.vw_item as
with ref as (
    select coalesce((select data_referencia from inv_ia.importacao
                     where ativa and tipo_arquivo = 'inventario_agentes'), current_date) as data_ref
),
inv as (select * from inv_ia.vw_inventario_atual),
cons as (select * from inv_ia.vw_consumo_item),
classe as (
    select k.* from inv_ia.classificacao_agente k
    join inv_ia.importacao i on i.id = k.importacao_id and i.ativa
),
nomes as (   -- quantos agentes criados no tenant dividem o mesmo nome (nome vazio conta como um nome)
    select lower(btrim(coalesce(nome, ''))) as nome_norm, count(*) as qtd
    from inv where publisher_type = 'Shared' group by 1
),
-- 1) agentes do inventário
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
           a.descricao, (a.instrucoes is not null)                 as tem_instrucoes,
           a.le_sharepoint_onedrive,
           cardinality(a.itens_sharepoint_onedrive)                as qtd_itens_sharepoint,
           a.usa_code_interpreter, a.gera_imagens,
           cardinality(a.arquivos_carregados)                      as qtd_arquivos,
           a.tem_arquivos, a.tem_custom_actions, a.custom_actions, a.canais,
           a.usuarios_compartilhados, a.sensibilidade,
           k.categoria, k.eixo_valor, k.confianca_categoria,
           case when k.grupo_criterio_c ilike '%confirmado%' then 'confirmado'
                when k.grupo_criterio_c is not null then 'recortado'
                -- sem classificação carregada: regra simplificada do critério C
                when a.publisher_type = 'Shared' and (a.creator_upn is not null or a.creator_id is not null) then 'confirmado'
                else 'recortado' end                               as recorte,
           coalesce(n.qtd, 0) > 1                                  as nome_repetido,
           coalesce(g.marcado_desativacao, false)                  as marcado_desativacao
    from inv a
    left join cons c on c.agent_id = a.bot_id and c.environment_id = coalesce(a.environment_id, '')
    left join classe k on k.title_id = a.title_id
    left join nomes n on a.publisher_type = 'Shared' and n.nome_norm = lower(btrim(coalesce(a.nome, '')))
    left join inv_ia.agente_governanca g on g.chave_item = a.title_id
),
-- 2) agentes e fluxos que só aparecem nos relatórios de consumo
ids_consumo as (
    select c.agent_id from inv_ia.consumo_agente c
    join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
    union
    select u.agent_id from inv_ia.consumo_usuario u
    join inv_ia.importacao i on i.id = u.importacao_id and i.ativa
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
nome_consumo as (   -- o nome com mais créditos, porque o mesmo agent_id pode ter mudado de nome
    select distinct on (x.agent_id) x.agent_id, x.agent_nome
    from (
        select c.agent_id, c.agent_nome, sum(c.creditos_faturados + c.creditos_nao_faturados) as creditos
        from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
        group by c.agent_id, c.agent_nome
        union all
        select u.agent_id, u.agent_nome, 0
        from inv_ia.consumo_usuario u join inv_ia.importacao i on i.id = u.importacao_id and i.ativa
        group by u.agent_id, u.agent_nome
    ) x
    order by x.agent_id, x.creditos desc, x.agent_nome
),
usuario_consumo as (
    select u.agent_id,
           count(distinct u.user_id) as usuarios,
           (array_agg(u.user_email order by u.creditos_usados desc) filter (where u.user_email is not null))[1] as principal_email
    from inv_ia.consumo_usuario u join inv_ia.importacao i on i.id = u.importacao_id and i.ativa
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
    left join classe k on k.agent_id_consumo = d.agent_id and k.title_id is null
    left join inv_ia.agente_governanca g on g.chave_item = 'C_' || d.agent_id
    where not exists (select 1 from inv a where a.bot_id = d.agent_id)
),
-- 3) agentes declarativos com uso que não constam no inventário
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
    from inv_ia.agente_declarativo_uso d
    join inv_ia.importacao i on i.id = d.importacao_id and i.ativa
    left join inv_ia.agente_governanca g on g.chave_item = d.agent_id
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
       -- alertas de governança
       (t.origem = 'tenant' and t.responsavel_email is null)                        as al_sem_dono,
       (t.origem = 'tenant' and coalesce(t.le_sharepoint_onedrive, false) and t.responsavel_email is null) as al_sp_sem_dono,
       (t.creditos_faturados > 5000)                                                as al_consumo_alto,
       (t.origem = 'tenant' and t.ultimo_uso is null)                               as al_sem_uso,
       (t.origem = 'tenant' and t.ultimo_uso is not null and t.ultimo_uso < r.data_ref - 90) as al_parado_90d,
       (t.origem = 'fora_inventario')                                               as al_fora_inventario,
       (t.origem = 'tenant' and t.descricao is null)                                as al_sem_descricao,
       t.marcado_desativacao                                                        as al_desativacao,
       -- lacunas de cadastro que não são alerta
       (t.origem = 'tenant' and t.sensibilidade is null)                            as la_sem_sensibilidade,
       (t.origem = 'tenant' and t.ultimo_uso is null and t.criado_em is not null
            and t.criado_em <= (r.data_ref::timestamp at time zone 'UTC') - interval '91 days') as la_sem_uso_antigo,
       (t.origem = 'tenant' and t.nome_repetido)                                    as la_nome_repetido,
       (t.origem = 'tenant' and not t.tem_instrucoes)                               as la_sem_instrucoes
from todos t cross join ref r;
