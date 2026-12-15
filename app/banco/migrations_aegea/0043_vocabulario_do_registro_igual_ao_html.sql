-- Versão da Aegea de migrations/0043_vocabulario_do_registro_igual_ao_html.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- O vocabulário do modal de registro passa a ser o do protótipo HTML (Rodada AL, 12/12/2026,
-- decisões Q1, Q5, Q12, Q14 e Q16 da paridade HTML × portal).
--
-- Só dados: nenhuma tabela ou coluna muda. Renomear é mapear: todo valor antigo tem par, e o
-- que estava gravado passa para o par na mesma transação. Idempotente.
-- Fica como está, por decisão: a s4 (login, 4 opções) e o rótulo "Produto de mercado".

-- 1. Tolerância à parada (Q14). As horas ficam iguais, exceto "Até 3 dias" (era "2 dias
-- úteis", 48 h). A faixa de cada valor (até 4 h, até 24 h, mais) não muda, então a
-- divergência criticidade × tolerância dá o mesmo resultado antes e depois.
insert into tolerancia_parada (codigo, rotulo, ordem, horas) values
  ('Até 15 minutos', 'Até 15 minutos', 0, 0),
  ('Até 1 hora', 'Até 1 hora', 1, 1),
  ('Até 4 horas', 'Até 4 horas', 2, 4),
  ('Até 1 dia', 'Até 1 dia', 3, 24),
  ('Até 3 dias', 'Até 3 dias', 4, 72),
  ('Até 1 semana', 'Até 1 semana', 5, 168),
  ('Mais de 1 semana', 'Mais de 1 semana', 6, 720)
on conflict (codigo) do nothing;

update ativo a set tolerancia = m.novo
  from (values
    ('Imediato', 'Até 15 minutos'),
    ('Até 1 h', 'Até 1 hora'),
    ('Até 4 h úteis', 'Até 4 horas'),
    ('1 dia útil', 'Até 1 dia'),
    ('2 dias úteis', 'Até 3 dias'),
    ('1 semana', 'Até 1 semana'),
    ('1 mês', 'Mais de 1 semana')
  ) as m(antigo, novo)
 where a.tolerancia = m.antigo;

-- A resolução de "criticidade × tolerância" vale para a assinatura `criticidade|tolerância`:
-- sem regravá-la, toda divergência já resolvida reabriria só pela troca do nome.
update divergencia_resolvida d
   set assinatura = split_part(d.assinatura, '|', 1) || '|' || m.novo
  from (values
    ('Imediato', 'Até 15 minutos'),
    ('Até 1 h', 'Até 1 hora'),
    ('Até 4 h úteis', 'Até 4 horas'),
    ('1 dia útil', 'Até 1 dia'),
    ('2 dias úteis', 'Até 3 dias'),
    ('1 semana', 'Até 1 semana'),
    ('1 mês', 'Mais de 1 semana')
  ) as m(antigo, novo)
 where d.divergencia_id = 'crit-tol' and split_part(d.assinatura, '|', 2) = m.antigo;

delete from tolerancia_parada
 where codigo in ('Imediato', 'Até 1 h', 'Até 4 h úteis', '1 dia útil', '2 dias úteis', '1 semana', '1 mês');

-- 2. Status (Q1): os rótulos do HTML. Os códigos ficam; "A confirmar" fica fora do registro.
update situacao_ativo set rotulo = 'Em uso' where codigo = 'em-uso';
update situacao_ativo set rotulo = 'Em transição / descontinuação' where codigo = 'substituicao';
update situacao_ativo set rotulo = 'Desativado' where codigo = 'desativado';

-- 3. Funções de negócio (Q12): 115 em 9 blocos. A renomeação mantém o id. "Totem" fica.
update funcao set nome = 'Retenção e fidelização' where id = 'P034';
update funcao set nome = 'Simulação hidráulica e validação de projetos' where id = 'P045';
update funcao set nome = 'Planejamento da Operação (Água)' where id = 'P057';
update funcao set nome = 'Planejamento da Operação (Esgoto)' where id = 'P061';

-- Quem marcou "Planejamento da Operação" não disse qual das duas: fica com as duas, e as
-- funções voltam a pedir confirmação.
update ativo set funcoes_confirmadas = false
 where funcoes_confirmadas
   and id in (select ativo_id from ativo_funcao where funcao_id = 'P057');
insert into ativo_funcao (ativo_id, funcao_id)
  select ativo_id, 'P061' from ativo_funcao where funcao_id = 'P057'
on conflict do nothing;
insert into ativo_impacto_funcao (ativo_id, funcao_id)
  select ativo_id, 'P061' from ativo_impacto_funcao where funcao_id = 'P057'
on conflict do nothing;

insert into bloco_de_capability (id, nome, area, ordem) values
  ('tecnicas', 'Funções técnicas', 'tec', 8)
on conflict (id) do nothing;
insert into funcao (id, bloco_id, grupo, nome, ordem) values
  ('T001', 'tecnicas', null, 'Ingestão & Armazenamento', 0),
  ('T002', 'tecnicas', null, 'Integridade e Qualidade de Dados', 1),
  ('T003', 'tecnicas', null, 'Relatórios & Dashboards', 2),
  ('T004', 'tecnicas', null, 'Gestão de Insights', 3),
  ('T005', 'tecnicas', null, 'Gestão de APIs & Middleware', 4),
  ('T006', 'tecnicas', null, 'Omnichannel (Canais)', 5),
  ('T007', 'tecnicas', null, 'Microsserviços', 6),
  ('T008', 'tecnicas', null, 'Dispositivos IoT/Edge', 7),
  ('T009', 'tecnicas', null, 'Automação Front/Backoffice', 8),
  ('T010', 'tecnicas', null, 'Tecnologias Emergentes (IA)', 9),
  ('T011', 'tecnicas', null, 'Gestão de Infraestrutura & Hardwares', 10),
  ('T012', 'tecnicas', null, 'Observabilidade', 11)
on conflict (id) do nothing;

-- 4. Perguntas do suporte (Q5). O registro oferece as 5 opções do HTML
-- (`dominio.perguntas.OPCOES_DO_REGISTRO`); o catálogo guarda as 7, e as respostas
-- "Área de negócio + TI" e "A própria área de negócio" continuam válidas.
update pergunta set rotulo_do_complemento = 'Qual empresa terceira?' where id = 'o2';
update pergunta set texto = 'Existe documentação (manual do usuário e documentação técnica)?'
 where id = 'i10';
update pergunta
   set texto = 'Existe um jeito manual de continuar o trabalho se ele parar?',
       opcoes = '["Não existe", "Sim, nunca testada", "Sim, testada"]'::jsonb
 where id = 'i8';

-- 5. Como integra e frequência (Q16): as listas do HTML, validadas no back
-- (`dominio.dependencias.MEIOS` e `FREQUENCIAS`). Os valores que a tela oferecia têm par;
-- um valor fora da lista antiga vai para a observação, para não se perder.
-- Duas opções antigas viram uma só: a original fica na observação, para não se perder.
update dependencia
   set observacao = concat_ws(' · ', 'Como integra (antes): ' || meio, nullif(observacao, ''))
 where meio in ('Fila / mensageria', 'Plataforma de integração (BTP, MuleSoft, OIC)');
update dependencia d set meio = m.novo
  from (values
    ('API (REST/SOAP)', 'API / webservice'),
    ('Arquivo (SFTP / pasta)', 'Arquivo automático (SFTP, pasta, CSV)'),
    ('Banco a banco', 'Banco a banco (PROC, DB link, JDBC, view)'),
    ('Fila / mensageria', 'Middleware ou barramento (CPI, PI, APIM, ESB)'),
    ('Plataforma de integração (BTP, MuleSoft, OIC)', 'Middleware ou barramento (CPI, PI, APIM, ESB)'),
    ('Manual / planilha', 'Manual')
  ) as m(antigo, novo)
 where d.meio = m.antigo;
update dependencia
   set observacao = concat_ws(' · ', 'Como integra: ' || meio, nullif(observacao, '')),
       meio = null
 where meio is not null
   and meio not in (
     'API / webservice', 'Arquivo automático (SFTP, pasta, CSV)',
     'Banco a banco (PROC, DB link, JDBC, view)',
     'Middleware ou barramento (CPI, PI, APIM, ESB)', 'Conector nativo do produto',
     'Agente instalado', 'Manual'
   );

update dependencia set frequencia = 'A cada hora' where frequencia = 'A cada hora ou menos';
update dependencia set frequencia = 'Diário' where frequencia = 'Diária';
update dependencia
   set observacao = concat_ws(' · ', 'Frequência: ' || frequencia, nullif(observacao, '')),
       frequencia = null
 where frequencia is not null
   and frequencia not in (
     'Tempo real', 'A cada hora', 'Diário', 'Semanal', 'Mensal', 'Sob demanda'
   );
