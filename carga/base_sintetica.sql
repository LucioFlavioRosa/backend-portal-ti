-- Inventário sintético para medir as telas. Só no banco local: nunca roda em deploy.
-- Aplicado por scripts/medir_telas.ps1 num banco recém-criado.
begin;

insert into torre (id, nome, lider, ativo, versao)
select 'torre-' || i, 'Torre ' || i, 'Liderança ' || i, true, 1 from generate_series(1, 8) i;

insert into n2 (id, torre_id, nome, owner, versao)
select 'n2-' || i, 'torre-' || (i % 8 + 1), 'N2 ' || i, 'Owner ' || i, 1
from generate_series(1, 30) i;

insert into pessoa (id, nome, versao)
select ('00000000-0000-4000-a000-' || lpad(i::text, 12, '0'))::uuid, 'Pessoa ' || i, 1
from generate_series(1, 80) i;

insert into area (id, nome, sinonimos, versao)
select ('00000000-0000-4000-b000-' || lpad(i::text, 12, '0'))::uuid, 'Área ' || i, '{}', 1
from generate_series(1, 20) i;

insert into tecnologia (id, tipo, produto, versao, chave_normalizada, fim_suporte_padrao,
                        fim_suporte_estendido, fonte_da_data, radar, radar_fonte)
select ('00000000-0000-4000-c000-' || lpad(i::text, 12, '0'))::uuid,
       (array['banco', 'so', 'runtime', 'framework'])[i % 4 + 1],
       'Tecnologia ' || i, '1', 'tecnologia-' || i,
       current_date + (i * 40 - 600),
       case when i % 3 = 0 then current_date + (i * 40 - 200) end,
       'sintética',
       (array['adotar', 'manter', 'evitar', 'proibido'])[i % 4 + 1],
       'Proposta Peers'
from generate_series(1, 40) i;

insert into ativo (id, codigo, nome, nome_normalizado, descricao, situacao, torre_id, n2_id,
                   responsavel_tecnico_id, responsavel_negocio_id, cmdb_codigo, criticidade,
                   tolerancia, camada_arquitetura, hospedagem_confirmada, funcoes_confirmadas,
                   natureza, natureza_confirmada, pai_id, subtipo_extensao, modelo_gestao,
                   gestao_confirmada, profundidade, classificacao_origem, versao)
select ('00000000-0000-4000-d000-' || lpad(i::text, 12, '0'))::uuid,
       'sistema-' || i, 'Sistema ' || i, 'sistema ' || i,
       'Descrição sintética do sistema número ' || i || ' para a medição',
       case when i % 25 = 0 then 'desativado'
            when i % 12 = 0 then 'confirmar'
            when i % 7 = 0 then 'implementacao'
            when i % 11 = 0 then 'substituicao'
            else 'em-uso' end,
       case when i % 20 = 0 then null else 'torre-' || ((i % 30 + 1) % 8 + 1) end,
       case when i % 9 = 0 or i % 20 = 0 then null else 'n2-' || (i % 30 + 1) end,
       case when i % 7 = 3 then null
            else ('00000000-0000-4000-a000-' || lpad((i % 80 + 1)::text, 12, '0'))::uuid end,
       case when i % 4 = 0 then null
            else ('00000000-0000-4000-a000-' || lpad((i % 70 + 1)::text, 12, '0'))::uuid end,
       case when i % 3 = 0 then null else 'CI' || i end,
       case when i % 10 = 0 then null
            else (array['Crítica', 'Alta', 'Média', 'Baixa'])[i % 4 + 1] end,
       case when i % 6 = 0 then null else '1 dia útil' end,
       (array['front', 'app', 'integ', 'dados', 'infra'])[i % 5 + 1],
       i % 3 <> 0, i % 2 = 0,
       case when i % 15 = 0 then null
            when i % 8 = 0 then 'modulo'
            when i % 13 = 0 then 'extensao'
            when i % 5 = 0 then 'desenvolvida'
            when i % 17 = 0 then 'automacao'
            else 'produto_mercado' end,
       i % 15 <> 0,
       case when i % 15 <> 0 and (i % 8 = 0 or i % 13 = 0)
            then ('00000000-0000-4000-d000-' || lpad((i % 20 * 3 + 1)::text, 12, '0'))::uuid end,
       case when i % 15 <> 0 and i % 8 <> 0 and i % 13 = 0 then 'terceiro' end,
       (array['ti', 'compartilhada', 'fornecedor', 'isolada'])[i % 4 + 1],
       true,
       (array['basica', 'intermediaria', 'profunda'])[i % 3 + 1],
       'registro', 1
from generate_series(1, 300) i;

insert into ativo_area (ativo_id, area_id, principal)
select a.id, ('00000000-0000-4000-b000-' || lpad((n % 20 + 1)::text, 12, '0'))::uuid, true
from (select id, row_number() over (order by id) n from ativo) a;

insert into ativo_hospedagem (ativo_id, hospedagem)
select a.id, (array['saas', 'azure', 'onprem', 'ot', 'confirmar'])[n % 5 + 1]
from (select id, row_number() over (order by id) n from ativo) a;

insert into ativo_funcao (ativo_id, funcao_id)
select a.id, f.id
from (select id, row_number() over (order by id) n from ativo) a
join (select id, row_number() over (order by id) m from funcao) f
  on f.m in ((a.n * 3) % 103 + 1, (a.n * 7) % 103 + 1, (a.n * 11) % 103 + 1)
on conflict do nothing;

insert into resposta (ativo_id, pergunta_id, valor, origem)
select a.id, p.id, '"Resposta sintética"', 'declarada'
from (select id, row_number() over (order by id) n from ativo) a
join (select id, row_number() over (order by id) m from pergunta) p on (a.n + p.m) % 3 <> 0;

insert into ativo_tecnologia (ativo_id, tecnologia_id, origem)
select a.id, ('00000000-0000-4000-c000-' || lpad(((a.n * k) % 40 + 1)::text, 12, '0'))::uuid, 'pessoa'
from (select id, row_number() over (order by id) n from ativo) a
cross join generate_series(1, 3) k
on conflict do nothing;

insert into dependencia (origem_id, destino_id, tipo, grau, fonte, declarada_no_ativo)
select a.id, b.id, t.tipo, t.grau, 'ficha:carga', a.id
from (select id, row_number() over (order by id) n from ativo) a
cross join (values (1, 'dados', null), (17, 'infra', null), (29, 'para', 'para')) t(salto, tipo, grau)
join (select id, row_number() over (order by id) m from ativo) b on b.m = (a.n + t.salto) % 300 + 1
on conflict do nothing;

commit;
analyze;
