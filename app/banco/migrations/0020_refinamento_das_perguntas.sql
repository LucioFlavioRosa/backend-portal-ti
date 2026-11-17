-- Refinamento das perguntas (README de refinamento de campos, 16/11/2026, PR 2).
-- Nenhuma resposta é apagada: pergunta retirada ou restrita guarda o que já foi respondido,
-- e toda conversão deixa o valor anterior em `ativo_auditoria`, pelo gatilho da 0012.

-- 1. Modelo -----------------------------------------------------------------------------

alter table pergunta
  add column destino text not null default 'ficha'
    check (destino in ('ficha', 'restrita', 'retirada')),
  add column restrita_a text[],
  add column aceita_evidencia boolean not null default false,
  add column rotulo_do_complemento text,
  add constraint restrita_diz_a_quem check ((destino = 'restrita') = (restrita_a is not null));
comment on column pergunta.destino is
  'ficha: pergunta-se; restrita: só os papéis de restrita_a leem e gravam; retirada: não se pergunta nem conta, e as respostas ficam.';
comment on column pergunta.restrita_a is 'Códigos de papel que leem e gravam a pergunta restrita.';
comment on column pergunta.aceita_evidencia is 'A ficha oferece "Anexar evidência" nesta pergunta.';
comment on column pergunta.rotulo_do_complemento is 'Rótulo do texto que acompanha o Sim/Não (ex.: "Qual?").';

alter table pergunta drop constraint pergunta_tipo_resposta_check;
alter table pergunta add constraint pergunta_tipo_resposta_check
  check (tipo_resposta in ('texto', 'opcoes', 'mes', 'dependencias', 'sim_nao'));

alter table pergunta_dispensa drop constraint pergunta_dispensa_por_check;
alter table pergunta_dispensa add constraint pergunta_dispensa_por_check
  check (por in ('natureza', 'gestao', 'quem', 'hospedagem'));
comment on column pergunta_dispensa.codigo is
  'natureza, modelo de gestão, quem construiu (respostas_do_registro.quem) ou hospedagem.';

alter table resposta add column complemento text;
comment on column resposta.complemento is 'Texto que acompanha uma resposta Sim/Não (ex.: qual indicador, o link).';

-- 2. Catálogo (tabela §3.2 do README) -----------------------------------------------------

update pergunta set destino = 'restrita', restrita_a = array['arquitetura', 'plataforma']
 where id in ('d4', 'o6', 's6', 's8', 't2', 'c3', 'e3');
update pergunta set destino = 'restrita', restrita_a = array['plataforma'] where id = 'i9';
update pergunta set destino = 'retirada'
 where id in ('o7', 'i2', 'i12', 'i7', 's5', 'b1', 'c2', 'e2');

update pergunta set nivel = 'profunda' where id in ('d2', 'o1', 'i10', 'p1');

update pergunta set
  texto = 'Ele alimenta algum indicador regulatório ou oficial?',
  tipo_resposta = 'sim_nao', opcoes = '["Sim", "Não"]'::jsonb, rotulo_do_complemento = 'Qual?'
 where id = 'd5';
update pergunta set
  texto = 'Existe pelo menos uma segunda pessoa que opera ou corrige o sistema?',
  tipo_resposta = 'sim_nao', opcoes = '["Sim", "Não"]'::jsonb, exemplo = null
 where id = 'o1';
-- Os textos por gestão da o1 pediam um nome; a pergunta agora é Sim/Não.
delete from pergunta_variante where pergunta_id = 'o1' and texto is not null and dica is null;
update pergunta set opcoes =
  '["Equipe interna da Aegea", "Fábrica de software contratada", "AMS (sustentação terceirizada)", "Fornecedor do produto", "Misto: interna + terceiros", "Área de negócio + TI", "A própria área de negócio"]'::jsonb
 where id = 'o2';
update pergunta set aceita_evidencia = true where id in ('o3', 'o4', 'o8', 'i4', 'i5', 'i11');
update pergunta set texto = 'Tipo de contrato', exemplo = 'Ex.: assinatura anual com suporte 24×7'
 where id = 'o4';
update pergunta set texto = 'Número aproximado de usuários', exemplo = 'Ex.: 1.050 usuários ativos'
 where id = 'o5';
update pergunta set opcoes = '["99,9% ou mais", "99,5%", "99% ou menos", "Sem SLA contratado"]'::jsonb
 where id = 'o8';
update pergunta set
  texto = 'Existe documentação?',
  tipo_resposta = 'sim_nao', opcoes = '["Sim", "Não"]'::jsonb, exemplo = null,
  rotulo_do_complemento = 'Link (opcional)'
 where id = 'i10';
update pergunta set
  texto = 'A recuperação foi testada nos últimos 12 meses (backup restaurado ou teste de desastre)?',
  opcoes = '["Sim", "Não", "Responsabilidade do fornecedor (SaaS)"]'::jsonb
 where id = 'i5';
update pergunta set
  texto = 'Ele é monitorado?',
  tipo_resposta = 'sim_nao',
  opcoes = '["Sim", "Não", "Responsabilidade do fornecedor (SaaS)"]'::jsonb,
  exemplo = null
 where id = 'i6';
update pergunta set
  texto = 'Existem contas de serviço ou chaves de acesso guardadas fora do cofre de senhas?',
  tipo_resposta = 'sim_nao', opcoes = '["Sim", "Não"]'::jsonb, exemplo = null
 where id = 's7';
update pergunta set
  texto = 'Existe informação que só está neste sistema?',
  tipo_resposta = 'sim_nao', opcoes = '["Sim", "Não"]'::jsonb, exemplo = null
 where id = 's9';
update pergunta set texto = 'Quando o sistema principal é atualizado, quem testa e corrige esta extensão?'
 where id = 'e1';

insert into pergunta_variante (pergunta_id, por, codigo, texto, dica) values
  ('d1', 'natureza', 'dados', 'De quais sistemas vêm os dados?', null);

insert into pergunta_dispensa (pergunta_id, por, codigo, motivo) values
  ('d3', 'natureza', 'dados', 'dados e analytics'),
  ('o3', 'natureza', 'dados', 'dados e analytics'),
  ('i11', 'natureza', 'dados', 'dados e analytics'),
  ('o5', 'natureza', 'componente', 'componente técnico'),
  ('s4', 'natureza', 'componente', 'componente técnico'),
  ('i8', 'natureza', 'componente', 'componente técnico'),
  ('s8', 'natureza', 'componente', 'componente técnico'),
  ('o3', 'quem', 'ti', 'construído pelo time de TI da Aegea'),
  ('o3', 'quem', 'area', 'construído pela área de negócio'),
  ('o3', 'quem', 'livre', 'software livre'),
  ('o8', 'quem', 'ti', 'construído pelo time de TI da Aegea'),
  ('o8', 'quem', 'area', 'construído pela área de negócio'),
  ('o8', 'quem', 'livre', 'software livre');

-- 3. Respostas ---------------------------------------------------------------------------
-- Idempotentes: rodar de novo não muda nada. "Não sei" e resposta vazia ficam como estão.
-- conversoes: inicio

-- o1, d5, i10, i6, s7 e s9 viram Sim/Não (decisão do dono do produto, 16/11/2026). O texto
-- da d5 e da i10 vira o complemento; nas outras, ele fica só no histórico.
update resposta r set
  complemento = case
    when r.pergunta_id in ('d5', 'i10')
     and lower(btrim(r.valor #>> '{}')) not in ('não', 'nao', 'ninguém', 'ninguem', 'não existe', 'nao existe')
    then coalesce(r.complemento, btrim(r.valor #>> '{}'))
    else r.complemento
  end,
  valor = to_jsonb(
    case when lower(btrim(r.valor #>> '{}')) in ('não', 'nao', 'ninguém', 'ninguem', 'não existe', 'nao existe')
         then 'Não' else 'Sim' end
  ),
  versao = r.versao + 1
 where r.pergunta_id in ('o1', 'd5', 'i10', 'i6', 's7', 's9')
   and jsonb_typeof(r.valor) = 'string'
   and not r.nao_sei
   and btrim(r.valor #>> '{}') <> ''
   and r.valor #>> '{}' not in ('Sim', 'Não', 'Responsabilidade do fornecedor (SaaS)');

-- i5: as opções antigas viram Sim ou Não.
update resposta set
  valor = to_jsonb(case when valor #>> '{}' = 'Restauração testada nos últimos 12 meses' then 'Sim' else 'Não' end),
  versao = versao + 1
 where pergunta_id = 'i5'
   and not nao_sei
   and valor #>> '{}' in (
     'Restauração testada nos últimos 12 meses', 'Existe, restauração nunca testada', 'Não existe'
   );

-- i12 com teste nos 12 meses anteriores à data da própria resposta prova a recuperação:
-- a i5 vira Sim (decisão de 16/11/2026), menos quando é do fornecedor ou "Não sei". O padrão
-- só aceita mês válido: com 2026-13, 	o_date abortaria a migration.
with recente as (
  select ativo_id, origem, derivada_de, respondida_por, respondida_em
    from resposta
   where pergunta_id = 'i12'
     and not nao_sei
     and valor #>> '{}' ~ '^\d{4}-(0[1-9]|1[0-2])$'
     and to_date(valor #>> '{}', 'YYYY-MM') between
         (date_trunc('month', respondida_em) - interval '11 months')::date and respondida_em::date
)
update resposta i5 set valor = '"Sim"'::jsonb, versao = i5.versao + 1
  from recente
 where i5.ativo_id = recente.ativo_id
   and i5.pergunta_id = 'i5'
   and not i5.nao_sei
   and i5.valor #>> '{}' not in ('Sim', 'Responsabilidade do fornecedor (SaaS)');

insert into resposta (ativo_id, pergunta_id, valor, nao_sei, origem, derivada_de, respondida_por, respondida_em, versao)
select i12.ativo_id, 'i5', '"Sim"'::jsonb, false, i12.origem, i12.derivada_de, i12.respondida_por, i12.respondida_em, 1
  from resposta i12
 where i12.pergunta_id = 'i12'
   and not i12.nao_sei
   and i12.valor #>> '{}' ~ '^\d{4}-(0[1-9]|1[0-2])$'
   and to_date(i12.valor #>> '{}', 'YYYY-MM') between
       (date_trunc('month', i12.respondida_em) - interval '11 months')::date and i12.respondida_em::date
   and not exists (select 1 from resposta i5 where i5.ativo_id = i12.ativo_id and i5.pergunta_id = 'i5');

-- c2 vai para a o2 vazia, só nos valores que têm par (decisão de 16/11/2026).
with de_para (antigo, novo) as (
  values ('Time interno da Aegea', 'Equipe interna da Aegea'),
         ('Fábrica de software contratada', 'Fábrica de software contratada')
)
update resposta o2 set
  valor = to_jsonb(de_para.novo), nao_sei = false,
  origem = c2.origem, derivada_de = c2.derivada_de, versao = o2.versao + 1
  from resposta c2 join de_para on c2.valor #>> '{}' = de_para.antigo
 where c2.pergunta_id = 'c2'
   and not c2.nao_sei
   and o2.ativo_id = c2.ativo_id
   and o2.pergunta_id = 'o2'
   and btrim(o2.valor #>> '{}') = '';

with de_para (antigo, novo) as (
  values ('Time interno da Aegea', 'Equipe interna da Aegea'),
         ('Fábrica de software contratada', 'Fábrica de software contratada')
)
insert into resposta (ativo_id, pergunta_id, valor, nao_sei, origem, derivada_de, respondida_por, respondida_em, versao)
select c2.ativo_id, 'o2', to_jsonb(de_para.novo), false, c2.origem, c2.derivada_de, c2.respondida_por, c2.respondida_em, 1
  from resposta c2 join de_para on c2.valor #>> '{}' = de_para.antigo
 where c2.pergunta_id = 'c2'
   and not c2.nao_sei
   and not exists (select 1 from resposta o2 where o2.ativo_id = c2.ativo_id and o2.pergunta_id = 'o2');

-- conversoes: fim
