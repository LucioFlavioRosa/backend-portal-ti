-- Ajustes da análise dos campos (simulação de jornadas sobre o protótipo v54, 17/11/2026).
-- Nenhuma resposta é apagada: a pergunta retirada guarda o que já foi respondido, e a
-- conversão do número de usuários deixa o valor anterior em `ativo_auditoria` (gatilho da 0012).

alter table pergunta drop constraint pergunta_tipo_resposta_check;
alter table pergunta add constraint pergunta_tipo_resposta_check
  check (tipo_resposta in ('texto', 'opcoes', 'mes', 'dependencias', 'sim_nao', 'numero'));

-- O nome da unidade controlada é infraestrutura crítica.
update pergunta set destino = 'restrita', restrita_a = array['arquitetura', 'plataforma']
 where id = 't1';

-- Retirada pode guardar a restrição que tinha: o que já foi respondido segue restrito no
-- histórico e nas evidências.
alter table pergunta drop constraint restrita_diz_a_quem;
alter table pergunta add constraint restrita_diz_a_quem check (
  case destino when 'restrita' then restrita_a is not null
               when 'ficha' then restrita_a is null
               else true end
);

-- Custo: faixa e centro de custo em perguntas separadas. A o6 sai, com as respostas e a restrição.
update pergunta set destino = 'retirada' where id = 'o6';
insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta,
                      tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem,
                      destino, restrita_a) values
  ('o9', 3, 'donos', 'Faixa de custo anual', 'profunda', false, 'opcoes', null,
   '["Até R$ 100 mil", "De R$ 100 mil a R$ 500 mil", "De R$ 500 mil a R$ 2 milhões", "Acima de R$ 2 milhões"]'::jsonb,
   'Somando licença, sustentação e infraestrutura no ano.', null, null, 16,
   'restrita', array['arquitetura', 'plataforma']),
  ('o10', 3, 'donos', 'Centro de custo', 'profunda', false, 'texto', null, null, null,
   'Ex.: 4100-TI', null, 16, 'restrita', array['arquitetura', 'plataforma']);
insert into pergunta_dispensa (pergunta_id, por, codigo, motivo) values
  ('o9', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('o10', 'natureza', 'modulo', 'módulo: herda da plataforma-pai');

-- Quem percebe a falha da automação: a função e o tempo, em respostas fechadas.
update pergunta set destino = 'retirada' where id = 'a5';
update pergunta set ordem = 39 where id = 'i9';
insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta,
                      tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('a6', 4, 'impacto', 'Se ele falhar, quem percebe primeiro?', 'intermediaria', false, 'opcoes', null,
   '["Alerta automático do monitoramento", "A equipe que cuida da automação", "A área que usa o resultado", "Ninguém, até alguém reclamar"]'::jsonb,
   null, null, array['automacao'], 37),
  ('a7', 4, 'impacto', 'Em quanto tempo a falha costuma ser percebida?', 'intermediaria', false, 'opcoes', null,
   '["Em minutos", "Em algumas horas", "No dia seguinte", "Em dias ou mais"]'::jsonb,
   null, null, array['automacao'], 38);

-- Número de usuários: só o número.
update pergunta set
  texto = 'Número aproximado de usuários ativos', tipo_resposta = 'numero', exemplo = 'Ex.: 1050'
 where id = 'o5';
-- conversoes: inicio
-- Idempotente. Só converte o que é claramente um número ("1.050", "1.050 usuários"); o resto
-- fica como está e a ficha pede o número na próxima edição.
update resposta set
  valor = to_jsonb(regexp_replace(substring(valor #>> '{}' from '^\s*([0-9][0-9.\s]*)'), '[.\s]', '', 'g')),
  versao = versao + 1
 where pergunta_id = 'o5'
   and not nao_sei
   and jsonb_typeof(valor) = 'string'
   and valor #>> '{}' ~ '^\s*[0-9]{1,3}(\.?[0-9]{3})*\s*(usu[áa]rios?( ativos)?)?\s*$'
   and valor #>> '{}' !~ '^[0-9]+$';
-- conversoes: fim
