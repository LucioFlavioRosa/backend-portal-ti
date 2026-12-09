-- Inventário de Agentes de IA: consultas do painel, dos temas e do detalhe de consumo.
-- Um bloco por indicador, gráfico ou quadro, começando em "-- @nome". Parâmetros como :nome.
-- Cada linha de gráfico clicável traz `filtro`: os parâmetros de GET /itens que contam a mesma barra.

-- @kpis_inventario
select (select count(*) from ia_inventario_atual)                                         as registros_inventario,
       count(*) filter (where origem = 'catalogo')                                         as catalogo_externo,
       count(*) filter (where origem = 'tenant')                                           as internos,
       count(*) filter (where origem = 'tenant' and status = 'Draft')                      as internos_rascunho,
       count(*) filter (where origem = 'tenant' and ultimo_uso is not null)                as internos_com_uso,
       round(100.0 * count(*) filter (where origem = 'tenant' and ultimo_uso is not null)
             / nullif(count(*) filter (where origem = 'tenant'), 0), 1)                    as pct_internos_com_uso,
       count(*) filter (where al_sem_uso)                                                  as internos_sem_uso,
       round(100.0 * count(*) filter (where al_sem_uso)
             / nullif(count(*) filter (where origem = 'tenant'), 0), 1)                    as pct_internos_sem_uso,
       count(*) filter (where origem = 'tenant' and ultimo_uso >= data_ref - 30)           as internos_usados_30d,
       count(*) filter (where al_sem_dono)                                                 as internos_sem_dono,
       round(100.0 * count(*) filter (where al_sem_dono)
             / nullif(count(*) filter (where origem = 'tenant'), 0), 1)                    as pct_internos_sem_dono,
       count(distinct responsavel_email) filter (where origem = 'tenant')                  as donos_distintos,
       count(*) filter (where origem <> 'fora_inventario'
            and extract(year from criado_em at time zone 'UTC') = extract(year from data_ref)) as criados_no_ano,
       count(*)                                                                            as itens_consolidados,
       count(*) filter (where origem = 'fora_inventario')                                  as fora_do_inventario,
       count(*) filter (where recorte = 'confirmado')                                      as confirmados_criterio_c,
       count(*) filter (where recorte = 'recortado')                                       as recortados,
       count(*) filter (where tipo = 'Fluxo')                                              as fluxos_power_automate
from ia_item;

-- @kpis_uso
select count(*) as usuarios_ativos, sum(u.sessoes) as sessoes,
       round(100.0 * max(u.sessoes) / nullif(sum(u.sessoes), 0), 1) as pct_sessoes_maior_usuario
from ia_usuario_ativo u join ia_importacao i on i.id = u.importacao_id and i.ativa;

-- @kpis_declarativos
select count(*) as agentes_declarativos_ativos, sum(d.respostas) as respostas_declarativos,
       count(*) filter (where d.usuarios_ativos_licenciados + d.usuarios_ativos_nao_licenciados <= 1)
         as declarativos_com_um_usuario
from ia_agente_declarativo_uso d join ia_importacao i on i.id = d.importacao_id and i.ativa;

-- @kpis_consumo
with por_agente as (
    select c.agent_id, sum(c.creditos_faturados) as fat, sum(c.creditos_nao_faturados) as nfat
    from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
    group by c.agent_id
)
select round(sum(fat), 1) as creditos_faturados, round(sum(nfat), 1) as creditos_nao_faturados,
       count(*) as itens_com_consumo, count(*) filter (where fat > 0) as itens_com_cobranca,
       round(100.0 * (select sum(fat) from (select fat from por_agente order by fat desc limit 3) t)
             / nullif(sum(fat), 0), 1) as pct_faturado_top3
from por_agente;

-- @kpis_consumo_tenant
with dia as (
    select d.data_uso, sum(d.consumo_pre_pago + d.consumo_payg) as total
    from ia_consumo_ambiente_dia d join ia_importacao i on i.id = d.importacao_id and i.ativa
    group by d.data_uso
)
select round(sum(total), 1) as creditos_tenant, round(max(total), 1) as pico_diario,
       (select data_uso from dia order by total desc, data_uso limit 1) as dia_do_pico,
       round(100.0 * max(total) / nullif(sum(total), 0), 1) as pct_pico_diario
from dia;

-- @plataformas
select plataforma, count(*) as total,
       count(*) filter (where status = 'Available')     as disponiveis,
       count(*) filter (where status = 'Draft')         as rascunhos,
       count(*) filter (where status = 'Not activated') as nao_ativados,
       count(*) filter (where ultimo_uso is not null)   as com_uso,
       count(*) filter (where al_sem_dono)              as sem_dono,
       jsonb_build_object('plataforma', plataforma, 'origem', 'tenant,catalogo') as filtro
from ia_item where origem <> 'fora_inventario'
group by plataforma order by total desc, plataforma;

-- @criacao_mensal
select to_char(criado_em at time zone 'UTC', 'YYYY-MM') as mes, plataforma, count(*) as agentes
from ia_item
where origem <> 'fora_inventario' and criado_em >= timestamptz '2025-01-01 00:00:00+00'
group by 1, 2 order by 1, 2;

-- @funil
select e.ordem, e.etapa, count(i.chave_item) filter (where c.conta) as agentes, e.filtro
from (select 1) um
cross join lateral (values
    (1, 'Itens consolidados (inventário + relatórios)', '{}'::jsonb),
    (2, 'Registros no inventário do tenant', '{"origem": "tenant,catalogo"}'::jsonb),
    (3, 'Criados por usuários do tenant', '{"origem": "tenant"}'::jsonb),
    (4, 'Confirmados pelo critério C', '{"recorte": "confirmado"}'::jsonb),
    (5, 'Confirmados com uso registrado', '{"recorte": "confirmado", "uso": "com"}'::jsonb),
    (6, 'Confirmados com consumo de créditos', '{"recorte": "confirmado", "consumo": "com"}'::jsonb)
) as e(ordem, etapa, filtro)
left join ia_item i on true
cross join lateral (select case e.ordem
    when 1 then true
    when 2 then i.origem <> 'fora_inventario'
    when 3 then i.origem = 'tenant'
    when 4 then i.recorte = 'confirmado'
    when 5 then i.recorte = 'confirmado' and i.ultimo_uso is not null
    else i.recorte = 'confirmado' and i.creditos_faturados + i.creditos_nao_faturados > 0
  end as conta) c
group by e.ordem, e.etapa, e.filtro order by e.ordem;

-- @categorias
select categoria,
       count(*) filter (where eixo_valor = 'Eficiência em Processos') as eficiencia_processos,
       count(*) filter (where eixo_valor = 'Assistente Pessoal')      as assistente_pessoal,
       count(*) filter (where eixo_valor = 'Produtos Inteligentes')   as produtos_inteligentes,
       count(*) as total,
       jsonb_build_object('categoria', categoria, 'recorte', 'confirmado') as filtro
from ia_item where recorte = 'confirmado' and categoria is not null
group by categoria order by total desc, categoria;

-- @lacunas
select l.lacuna, l.agentes, coalesce(round(100.0 * l.agentes / nullif(t.internos, 0), 1), 0) as pct,
       l.filtro
from (select count(*) filter (where origem = 'tenant') as internos from ia_item) t,
lateral (
    select 1 as ordem, 'Sem rótulo de sensibilidade' as lacuna, count(*) filter (where la_sem_sensibilidade) as agentes,
           '{"lacuna": "sem_sensibilidade"}'::jsonb as filtro from ia_item
    union all select 2, 'Sem nenhum uso registrado', count(*) filter (where al_sem_uso),
           '{"alerta": "sem_uso"}'::jsonb from ia_item
    union all select 3, 'Sem uso e criado há mais de 90 dias', count(*) filter (where la_sem_uso_antigo),
           '{"lacuna": "sem_uso_antigo"}'::jsonb from ia_item
    union all select 4, 'Em rascunho (não publicado)', count(*) filter (where origem = 'tenant' and status = 'Draft'),
           '{"status": "Draft", "origem": "tenant"}'::jsonb from ia_item
    union all select 5, 'Nome repetido em outro agente', count(*) filter (where la_nome_repetido),
           '{"lacuna": "nome_repetido"}'::jsonb from ia_item
    union all select 6, 'Sem dono identificado', count(*) filter (where al_sem_dono),
           '{"alerta": "sem_dono"}'::jsonb from ia_item
    union all select 7, 'Sem descrição', count(*) filter (where al_sem_descricao),
           '{"alerta": "sem_descricao"}'::jsonb from ia_item
    union all select 8, 'Sem instruções no export', count(*) filter (where la_sem_instrucoes),
           '{"lacuna": "sem_instrucoes"}'::jsonb from ia_item
    union all select 9, 'Lê SharePoint/OneDrive e não tem dono', count(*) filter (where al_sp_sem_dono),
           '{"alerta": "sp_sem_dono"}'::jsonb from ia_item
) l
order by l.agentes desc, l.ordem;

-- @capacidades
select c.codigo, c.capacidade, c.agentes, jsonb_build_object('capacidade', c.codigo, 'origem', 'tenant') as filtro
from lateral (
    select 1 as ordem, 'codigo' as codigo, 'Interpretador de código' as capacidade,
           count(*) filter (where usa_code_interpreter) as agentes from ia_item where origem = 'tenant'
    union all select 2, 'imagens', 'Geração de imagens', count(*) filter (where gera_imagens)
           from ia_item where origem = 'tenant'
    union all select 3, 'sharepoint', 'Leitura de SharePoint/OneDrive', count(*) filter (where le_sharepoint_onedrive)
           from ia_item where origem = 'tenant'
    union all select 4, 'arquivos', 'Arquivos carregados como conhecimento', count(*) filter (where tem_arquivos)
           from ia_item where origem = 'tenant'
    union all select 5, 'acoes', 'Ações e conectores (custom actions)', count(*) filter (where tem_custom_actions)
           from ia_item where origem = 'tenant'
) c
order by c.agentes desc, c.ordem;

-- @adocao_top
select d.agent_id, d.nome, d.tipo_criador,
       d.usuarios_ativos_licenciados + d.usuarios_ativos_nao_licenciados as usuarios, d.respostas,
       exists (select 1 from ia_inventario_atual a where a.title_id = d.agent_id) as no_inventario,
       d.agent_id as chave_item
from ia_agente_declarativo_uso d join ia_importacao i on i.id = d.importacao_id and i.ativa
order by d.respostas desc, d.nome limit 12;

-- @empresas
with criados as (
    select empresa, count(*) as agentes_criados from ia_item
    where origem = 'tenant' and empresa is not null group by empresa
), ativos as (
    select split_part(u.upn, '@', 2) as empresa, count(*) as usuarios_ativos, sum(u.sessoes) as sessoes
    from ia_usuario_ativo u join ia_importacao i on i.id = u.importacao_id and i.ativa group by 1
)
select coalesce(c.empresa, a.empresa) as empresa, coalesce(c.agentes_criados, 0) as agentes_criados,
       coalesce(a.usuarios_ativos, 0) as usuarios_ativos, coalesce(a.sessoes, 0) as sessoes,
       jsonb_build_object('empresa', coalesce(c.empresa, a.empresa), 'origem', 'tenant') as filtro
from criados c full join ativos a on a.empresa = c.empresa
order by agentes_criados desc, usuarios_ativos desc, empresa limit 10;

-- @consumo_diario
select d.data_uso, round(sum(d.consumo_pre_pago), 1) as pre_pago, round(sum(d.consumo_payg), 1) as pay_as_you_go
from ia_consumo_ambiente_dia d join ia_importacao i on i.id = d.importacao_id and i.ativa
group by d.data_uso order by d.data_uso;

-- @dias_maior_consumo
select d.data_uso, round(sum(d.consumo_pre_pago + d.consumo_payg), 1) as total
from ia_consumo_ambiente_dia d join ia_importacao i on i.id = d.importacao_id and i.ativa
group by d.data_uso having sum(d.consumo_pre_pago + d.consumo_payg) > 0
order by total desc, d.data_uso limit 30;

-- @detalhe_dia
select coalesce(d.environment_nome, d.environment_id) as ambiente,
       round(sum(d.consumo_pre_pago), 1) as pre_pago, round(sum(d.consumo_payg), 1) as pay_as_you_go
from ia_consumo_ambiente_dia d join ia_importacao i on i.id = d.importacao_id and i.ativa
where d.data_uso = cast(:valor as date)
group by 1 having sum(d.consumo_pre_pago + d.consumo_payg) > 0
order by sum(d.consumo_pre_pago + d.consumo_payg) desc, 1;

-- @consumo_por_modelo
select coalesce(c.modelo_llm, '(modelo não informado)') as nome,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados,
       count(distinct c.agent_id) as agentes
from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
group by 1 order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc, 1;

-- @consumo_por_recurso
select coalesce(c.recurso, '(não informado)') as nome,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados,
       count(distinct c.agent_id) as agentes
from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
group by 1 order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc, 1;

-- @detalhe_modelo
select (array_agg(c.agent_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as agente,
       c.agent_id,
       (select t.chave_item from ia_item t where t.bot_id = c.agent_id
        order by t.environment_id is not distinct from
                 (array_agg(c.environment_id order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] desc, t.chave_item
        limit 1) as chave_item,
       (array_agg(c.environment_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as ambiente,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados
from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
where coalesce(c.modelo_llm, '(modelo não informado)') = :valor
group by c.agent_id order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc, c.agent_id limit 10;

-- @detalhe_recurso
select (array_agg(c.agent_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as agente,
       c.agent_id,
       (select t.chave_item from ia_item t where t.bot_id = c.agent_id
        order by t.environment_id is not distinct from
                 (array_agg(c.environment_id order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] desc, t.chave_item
        limit 1) as chave_item,
       (array_agg(c.environment_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as ambiente,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados
from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
where coalesce(c.recurso, '(não informado)') = :valor
group by c.agent_id order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc, c.agent_id limit 10;

-- @consumo_top_agentes
select row_number() over (order by sum(c.creditos_faturados) desc, c.agent_id) as pos,
       (array_agg(c.agent_nome order by c.creditos_faturados desc))[1] as agente, c.agent_id,
       (select t.chave_item from ia_item t where t.bot_id = c.agent_id
        order by t.environment_id is not distinct from
                 (array_agg(c.environment_id order by c.creditos_faturados + c.creditos_nao_faturados desc))[1]
                 desc, t.chave_item
        limit 1) as chave_item,
       (array_agg(c.environment_nome order by c.creditos_faturados desc))[1] as ambiente,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados
from ia_consumo_agente c join ia_importacao i on i.id = c.importacao_id and i.ativa
group by c.agent_id order by sum(c.creditos_faturados) desc, c.agent_id limit 12;

-- @item_resumo
select chave_item, tipo, origem, nome, plataforma, status, empresa,
       case when origem = 'catalogo' then
           case when publisher_type = 'FirstParty' then 'Microsoft' else publisher end end as fornecedor,
       criado_em, ultimo_uso, dias_sem_uso, usuarios_ativos, total_sessoes, creditos_faturados,
       array_remove(array[
           case when al_sem_dono then 'sem_dono' end, case when al_sp_sem_dono then 'sp_sem_dono' end,
           case when al_consumo_alto then 'consumo_alto' end, case when al_sem_uso then 'sem_uso' end,
           case when al_parado_90d then 'parado_90d' end, case when al_fora_inventario then 'fora_inventario' end,
           case when al_sem_descricao then 'sem_descricao' end, case when al_desativacao then 'desativacao' end
       ], null) as alertas
from ia_item

-- @filtro_de_itens  (condição de GET /itens sobre `ia_item i`: filtro nulo é sem filtro; `q` já é padrão de like)
(cast(:q as text) is null or i.nome ilike cast(:q as text) or i.chave_item ilike cast(:q as text))
and (cast(:tipo as text) is null or i.tipo = cast(:tipo as text))
and (cast(:origem as text) is null or i.origem = any (string_to_array(cast(:origem as text), ',')))
and (cast(:plataforma as text) is null or i.plataforma = cast(:plataforma as text))
and (cast(:status as text) is null or i.status = cast(:status as text))
and (cast(:empresa as text) is null or i.empresa = cast(:empresa as text))
and (cast(:uso as text) is null or (cast(:uso as text) = 'com') = (i.ultimo_uso is not null))
and (cast(:consumo as text) is null or i.creditos_faturados + i.creditos_nao_faturados > 0)
and (cast(:categoria as text) is null or i.categoria = cast(:categoria as text))
and (cast(:recorte as text) is null or i.recorte = cast(:recorte as text))
and (cast(:mes as text) is null or to_char(i.criado_em at time zone 'UTC', 'YYYY-MM') = cast(:mes as text))
and (cast(:alerta as text) is null or case cast(:alerta as text)
       when 'sem_dono' then i.al_sem_dono             when 'sp_sem_dono' then i.al_sp_sem_dono
       when 'consumo_alto' then i.al_consumo_alto     when 'sem_uso' then i.al_sem_uso
       when 'parado_90d' then i.al_parado_90d         when 'fora_inventario' then i.al_fora_inventario
       when 'sem_descricao' then i.al_sem_descricao   when 'desativacao' then i.al_desativacao
       else false end)
and (cast(:lacuna as text) is null or case cast(:lacuna as text)
       when 'sem_sensibilidade' then i.la_sem_sensibilidade   when 'sem_uso_antigo' then i.la_sem_uso_antigo
       when 'nome_repetido' then i.la_nome_repetido           when 'sem_instrucoes' then i.la_sem_instrucoes
       else false end)
and (cast(:capacidade as text) is null or case cast(:capacidade as text)
       when 'codigo' then i.usa_code_interpreter      when 'imagens' then i.gera_imagens
       when 'sharepoint' then i.le_sharepoint_onedrive when 'arquivos' then i.tem_arquivos
       when 'acoes' then i.tem_custom_actions
       else false end)

-- @opcoes_de_filtro
select 'tipos' as grupo, tipo as valor, count(*) as total from ia_item group by tipo
union all select 'plataformas', plataforma, count(*) from ia_item group by plataforma
union all select 'status', status, count(*) from ia_item group by status
union all select 'empresas', empresa, count(*) from ia_item where empresa is not null group by empresa
union all select 'categorias', categoria, count(*) from ia_item where categoria is not null group by categoria
order by grupo, total desc, valor;

-- @alertas
select count(*) filter (where al_sem_dono)        as sem_dono,
       count(*) filter (where al_sp_sem_dono)     as sp_sem_dono,
       count(*) filter (where al_consumo_alto)    as consumo_alto,
       count(*) filter (where al_sem_uso)         as sem_uso,
       count(*) filter (where al_parado_90d)      as parado_90d,
       count(*) filter (where al_fora_inventario) as fora_inventario,
       count(*) filter (where al_sem_descricao)   as sem_descricao,
       count(*) filter (where al_desativacao)     as desativacao
from ia_item;

-- @ficha
select chave_item, tipo, origem, nome, plataforma, status, title_id, bot_id, environment_id, environment_nome,
       canais, criado_em, modificado_em,
       case when origem = 'catalogo' then
           case when publisher_type = 'FirstParty' then 'Microsoft' else publisher end end as fornecedor,
       responsavel_email, responsavel_origem, empresa, responsavel_email is not null as tem_dono,
       usuarios_compartilhados, ultimo_uso, dias_sem_uso, usuarios_ativos, total_sessoes,
       creditos_faturados, creditos_nao_faturados,
       le_sharepoint_onedrive, qtd_itens_sharepoint, usa_code_interpreter, gera_imagens, tem_arquivos,
       qtd_arquivos, tem_custom_actions, custom_actions, tem_instrucoes,
       categoria, eixo_valor, confianca_categoria, recorte, sensibilidade,
       descricao, marcado_desativacao, data_ref as data_referencia,
       al_sem_dono, al_sp_sem_dono, al_consumo_alto, al_sem_uso, al_parado_90d, al_fora_inventario,
       al_sem_descricao, al_desativacao,
       coalesce((select g.versao from ia_agente_governanca g where g.chave_item = ia_item.chave_item), 0)
           as versao
from ia_item where chave_item = :chave;

-- @historico_do_item
select e.id, e.tipo, e.descricao, u.nome as autor, e.criado_em
from ia_agente_evento e join usuario u on u.id = e.autor
where e.chave_item = :chave
order by e.criado_em desc, e.id desc;
