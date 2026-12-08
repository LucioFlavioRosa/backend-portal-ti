-- Inventário de Agentes de IA · consultas de referência
-- Uma consulta por indicador, gráfico ou tabela das telas. Cada bloco começa com "-- @nome".
-- Todas foram executadas em PostgreSQL com os exports reais de 24/11/2026; os resultados estão em
-- referencia/valores-de-conferencia.json. Parâmetros aparecem como :nome.

-- @kpis_inventario
select (select count(*) from inv_ia.vw_inventario_atual)                                   as registros_inventario,
       count(*) filter (where origem = 'catalogo')                                         as catalogo_externo,
       count(*) filter (where origem = 'tenant')                                           as internos,
       count(*) filter (where origem = 'tenant' and status = 'Draft')                      as internos_rascunho,
       count(*) filter (where origem = 'tenant' and ultimo_uso is not null)                as internos_com_uso,
       count(*) filter (where al_sem_uso)                                                  as internos_sem_uso,
       count(*) filter (where origem = 'tenant' and ultimo_uso >= data_ref - 30)           as internos_usados_30d,
       count(*) filter (where al_sem_dono)                                                 as internos_sem_dono,
       count(distinct responsavel_email) filter (where origem = 'tenant')                  as donos_distintos,
       count(*) filter (where origem <> 'fora_inventario'
            and extract(year from criado_em at time zone 'UTC') = extract(year from data_ref)) as criados_no_ano,
       count(*) filter (where origem = 'fora_inventario')                                  as fora_do_inventario,
       count(*) filter (where recorte = 'confirmado')                                      as confirmados_criterio_c
from inv_ia.vw_item;

-- @kpis_uso
select count(*) as usuarios_ativos, sum(u.sessoes) as sessoes,
       round(100.0 * max(u.sessoes) / nullif(sum(u.sessoes), 0), 1) as pct_sessoes_maior_usuario,
       count(*) filter (where u.data_corrigida) as datas_corrigidas
from inv_ia.usuario_ativo u join inv_ia.importacao i on i.id = u.importacao_id and i.ativa;

-- @kpis_declarativos
select count(*) as agentes_ativos, sum(d.respostas) as respostas,
       count(*) filter (where d.usuarios_ativos_licenciados + d.usuarios_ativos_nao_licenciados <= 1) as com_um_usuario
from inv_ia.agente_declarativo_uso d join inv_ia.importacao i on i.id = d.importacao_id and i.ativa;

-- @kpis_consumo
with por_agente as (
    select c.agent_id, sum(c.creditos_faturados) as fat, sum(c.creditos_nao_faturados) as nfat
    from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
    group by c.agent_id
)
select round(sum(fat), 1) as creditos_faturados, round(sum(nfat), 1) as creditos_nao_faturados,
       count(*) as itens_com_consumo, count(*) filter (where fat > 0) as itens_com_cobranca,
       round(100.0 * (select sum(fat) from (select fat from por_agente order by fat desc limit 3) t) / nullif(sum(fat), 0), 1) as pct_faturado_top3
from por_agente;

-- @kpis_consumo_tenant
with dia as (
    select d.data_uso, sum(d.consumo_pre_pago + d.consumo_payg) as total
    from inv_ia.consumo_ambiente_dia d join inv_ia.importacao i on i.id = d.importacao_id and i.ativa
    group by d.data_uso
)
select round(sum(total), 1) as creditos_tenant, round(max(total), 1) as pico_diario,
       (select data_uso from dia order by total desc limit 1) as dia_do_pico,
       round(100.0 * max(total) / nullif(sum(total), 0), 1) as pct_pico_diario
from dia;

-- @plataformas
select plataforma, count(*) as total,
       count(*) filter (where status = 'Available')     as disponiveis,
       count(*) filter (where status = 'Draft')         as rascunhos,
       count(*) filter (where status = 'Not activated') as nao_ativados,
       count(*) filter (where ultimo_uso is not null)   as com_uso,
       count(*) filter (where al_sem_dono)              as sem_dono
from inv_ia.vw_item where origem <> 'fora_inventario'
group by plataforma order by total desc;

-- @criacao_mensal
select to_char(criado_em at time zone 'UTC', 'YYYY-MM') as mes, plataforma, count(*) as agentes
from inv_ia.vw_item
where origem <> 'fora_inventario' and criado_em >= timestamptz '2025-01-01 00:00:00+00'
group by 1, 2 order by 1, 2;

-- @funil
select 1 as ordem, 'Itens consolidados (inventário + relatórios)' as etapa, count(*) as agentes from inv_ia.vw_item
union all select 2, 'Registros no inventário do tenant', count(*) from inv_ia.vw_item where origem <> 'fora_inventario'
union all select 3, 'Criados por usuários do tenant', count(*) from inv_ia.vw_item where origem = 'tenant'
union all select 4, 'Confirmados pelo critério C', count(*) from inv_ia.vw_item where recorte = 'confirmado'
union all select 5, 'Confirmados com uso registrado', count(*) from inv_ia.vw_item where recorte = 'confirmado' and ultimo_uso is not null
union all select 6, 'Confirmados com consumo de créditos', count(*) from inv_ia.vw_item where recorte = 'confirmado' and creditos_faturados + creditos_nao_faturados > 0
order by 1;

-- @categorias
select categoria,
       count(*) filter (where eixo_valor = 'Eficiência em Processos') as eficiencia_processos,
       count(*) filter (where eixo_valor = 'Assistente Pessoal')      as assistente_pessoal,
       count(*) filter (where eixo_valor = 'Produtos Inteligentes')   as produtos_inteligentes,
       count(*) as total
from inv_ia.vw_item where recorte = 'confirmado' and categoria is not null
group by categoria order by total desc;

-- @lacunas
select l.lacuna, l.agentes, round(100.0 * l.agentes / nullif(t.internos, 0), 1) as pct
from (select count(*) filter (where origem = 'tenant') as internos from inv_ia.vw_item) t,
lateral (
    select 'Sem rótulo de sensibilidade' as lacuna, count(*) filter (where la_sem_sensibilidade) as agentes from inv_ia.vw_item
    union all select 'Sem nenhum uso registrado', count(*) filter (where al_sem_uso) from inv_ia.vw_item
    union all select 'Sem uso e criado há mais de 90 dias', count(*) filter (where la_sem_uso_antigo) from inv_ia.vw_item
    union all select 'Em rascunho (não publicado)', count(*) filter (where origem = 'tenant' and status = 'Draft') from inv_ia.vw_item
    union all select 'Nome repetido em outro agente', count(*) filter (where la_nome_repetido) from inv_ia.vw_item
    union all select 'Sem dono identificado', count(*) filter (where al_sem_dono) from inv_ia.vw_item
    union all select 'Sem descrição', count(*) filter (where al_sem_descricao) from inv_ia.vw_item
    union all select 'Sem instruções no export', count(*) filter (where la_sem_instrucoes) from inv_ia.vw_item
    union all select 'Lê SharePoint/OneDrive e não tem dono', count(*) filter (where al_sp_sem_dono) from inv_ia.vw_item
) l
order by l.agentes desc;

-- @capacidades
select c.capacidade, c.agentes
from lateral (
    select 'Interpretador de código' as capacidade, count(*) filter (where usa_code_interpreter) as agentes from inv_ia.vw_item where origem = 'tenant'
    union all select 'Geração de imagens', count(*) filter (where gera_imagens) from inv_ia.vw_item where origem = 'tenant'
    union all select 'Leitura de SharePoint/OneDrive', count(*) filter (where le_sharepoint_onedrive) from inv_ia.vw_item where origem = 'tenant'
    union all select 'Arquivos carregados como conhecimento', count(*) filter (where tem_arquivos) from inv_ia.vw_item where origem = 'tenant'
    union all select 'Ações e conectores (custom actions)', count(*) filter (where tem_custom_actions) from inv_ia.vw_item where origem = 'tenant'
) c
order by c.agentes desc;

-- @alertas
select count(*) filter (where al_sem_dono)        as sem_dono,
       count(*) filter (where al_sp_sem_dono)     as sp_sem_dono,
       count(*) filter (where al_consumo_alto)    as consumo_alto,
       count(*) filter (where al_sem_uso)         as sem_uso,
       count(*) filter (where al_parado_90d)      as parado_90d,
       count(*) filter (where al_fora_inventario) as fora_inventario,
       count(*) filter (where al_sem_descricao)   as sem_descricao,
       count(*) filter (where al_desativacao)     as marcado_desativacao
from inv_ia.vw_item;

-- @adocao_top
select d.agent_id, d.nome, d.tipo_criador,
       d.usuarios_ativos_licenciados + d.usuarios_ativos_nao_licenciados as usuarios, d.respostas,
       exists (select 1 from inv_ia.vw_inventario_atual a where a.title_id = d.agent_id) as no_inventario
from inv_ia.agente_declarativo_uso d join inv_ia.importacao i on i.id = d.importacao_id and i.ativa
order by d.respostas desc, d.nome limit 12;

-- @empresas
with criados as (
    select empresa, count(*) as agentes_criados from inv_ia.vw_item
    where origem = 'tenant' and empresa is not null group by empresa
), ativos as (
    select split_part(u.upn, '@', 2) as empresa, count(*) as usuarios_ativos, sum(u.sessoes) as sessoes
    from inv_ia.usuario_ativo u join inv_ia.importacao i on i.id = u.importacao_id and i.ativa group by 1
)
select coalesce(c.empresa, a.empresa) as empresa, coalesce(c.agentes_criados, 0) as agentes_criados,
       coalesce(a.usuarios_ativos, 0) as usuarios_ativos, coalesce(a.sessoes, 0) as sessoes
from criados c full join ativos a on a.empresa = c.empresa
order by agentes_criados desc, usuarios_ativos desc limit 10;

-- @consumo_diario
select d.data_uso, round(sum(d.consumo_pre_pago), 1) as pre_pago, round(sum(d.consumo_payg), 1) as pay_as_you_go
from inv_ia.consumo_ambiente_dia d join inv_ia.importacao i on i.id = d.importacao_id and i.ativa
group by d.data_uso order by d.data_uso;

-- @consumo_dia_por_ambiente  (parâmetro :dia)
select coalesce(d.environment_nome, d.environment_id) as ambiente,
       round(sum(d.consumo_pre_pago), 1) as pre_pago, round(sum(d.consumo_payg), 1) as pay_as_you_go
from inv_ia.consumo_ambiente_dia d join inv_ia.importacao i on i.id = d.importacao_id and i.ativa
where d.data_uso = :dia
group by 1 having sum(d.consumo_pre_pago + d.consumo_payg) > 0
order by sum(d.consumo_pre_pago + d.consumo_payg) desc;

-- @consumo_por_modelo
select coalesce(c.modelo_llm, '(modelo não informado)') as modelo,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados,
       count(distinct c.agent_id) as agentes
from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
group by 1 order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc;

-- @consumo_por_recurso
select coalesce(c.recurso, '(não informado)') as recurso,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados,
       count(distinct c.agent_id) as agentes
from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
group by 1 order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc;

-- @consumo_agentes_de_um_modelo  (parâmetro :modelo; trocar modelo_llm por recurso para o detalhe por recurso)
select (array_agg(c.agent_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as agente,
       c.agent_id,
       (array_agg(c.environment_nome order by c.creditos_faturados + c.creditos_nao_faturados desc))[1] as ambiente,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados
from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
where coalesce(c.modelo_llm, '(modelo não informado)') = :modelo
group by c.agent_id order by sum(c.creditos_faturados + c.creditos_nao_faturados) desc limit 10;

-- @consumo_top_agentes
select row_number() over (order by sum(c.creditos_faturados) desc) as pos,
       (array_agg(c.agent_nome order by c.creditos_faturados desc))[1] as agente, c.agent_id,
       (array_agg(c.environment_nome order by c.creditos_faturados desc))[1] as ambiente,
       round(sum(c.creditos_faturados), 1) as faturados, round(sum(c.creditos_nao_faturados), 1) as nao_faturados
from inv_ia.consumo_agente c join inv_ia.importacao i on i.id = c.importacao_id and i.ativa
group by c.agent_id order by sum(c.creditos_faturados) desc limit 12;

-- @fluxos_power_automate
select nome, responsavel_email is not null as tem_dono, usuarios_ativos, creditos_faturados, creditos_nao_faturados
from inv_ia.vw_item where tipo = 'Fluxo' order by creditos_nao_faturados desc;

-- @inventario_lista  (listagem: todo filtro é opcional, nulo = sem filtro; os nomes são os dos parâmetros de GET /itens)
select chave_item, tipo, origem, nome, plataforma, status, empresa, ultimo_uso, usuarios_ativos, creditos_faturados,
       al_sem_dono, al_sp_sem_dono, al_consumo_alto, al_sem_uso, al_parado_90d, al_fora_inventario, al_sem_descricao, al_desativacao,
       count(*) over () as total_filtrado
from inv_ia.vw_item
where (cast(:q as text) is null or nome ilike '%' || cast(:q as text) || '%' or chave_item ilike '%' || cast(:q as text) || '%')
  and (cast(:tipo as text) is null or tipo = cast(:tipo as text))
  and (cast(:origem as text) is null or origem = any (string_to_array(cast(:origem as text), ',')))
  and (cast(:plataforma as text) is null or plataforma = cast(:plataforma as text))
  and (cast(:status as text) is null or status = cast(:status as text))
  and (cast(:empresa as text) is null or empresa = cast(:empresa as text))
  and (cast(:uso as text) is null or (cast(:uso as text) = 'com') = (ultimo_uso is not null))
  and (cast(:consumo as text) is null or creditos_faturados + creditos_nao_faturados > 0)
  and (cast(:categoria as text) is null or categoria = cast(:categoria as text))
  and (cast(:recorte as text) is null or recorte = cast(:recorte as text))
  and (cast(:mes as text) is null or to_char(criado_em at time zone 'UTC', 'YYYY-MM') = cast(:mes as text))
  and (cast(:alerta as text) is null or case cast(:alerta as text)
         when 'sem_dono' then al_sem_dono             when 'sp_sem_dono' then al_sp_sem_dono
         when 'consumo_alto' then al_consumo_alto     when 'sem_uso' then al_sem_uso
         when 'parado_90d' then al_parado_90d         when 'fora_inventario' then al_fora_inventario
         when 'sem_descricao' then al_sem_descricao   when 'desativacao' then al_desativacao
         else false end)
  and (cast(:lacuna as text) is null or case cast(:lacuna as text)
         when 'sem_sensibilidade' then la_sem_sensibilidade   when 'sem_uso_antigo' then la_sem_uso_antigo
         when 'nome_repetido' then la_nome_repetido           when 'sem_instrucoes' then la_sem_instrucoes
         else false end)
  and (cast(:capacidade as text) is null or case cast(:capacidade as text)
         when 'codigo' then usa_code_interpreter      when 'imagens' then gera_imagens
         when 'sharepoint' then le_sharepoint_onedrive when 'arquivos' then tem_arquivos
         when 'acoes' then tem_custom_actions
         else false end)
order by total_sessoes desc, nome nulls last, chave_item
limit 10 offset 0;
