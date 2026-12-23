-- A plataforma da varredura: a marca na ficha que diz qual ativo é o Databricks, a outra ponta
-- dos detalhes que a coleta do Databricks grava em cada ativo. Com um único ativo marcado, cada
-- ativo com detalhes ganha a ligação de dados com ele, a confirmar; sem marca ou com duas, nenhuma.
--
-- 1. O tipo novo não é chave de casamento: nenhum leitor da varredura o traz, e o casamento só
--    compara os identificadores que a linha da coleta traz.
-- 2. O formato aceita só "databricks", sem diferença de maiúsculas e só em ASCII (o domínio
--    aplica `re.fullmatch` sobre o valor sem espaços nas pontas; a letra parecida de outro
--    alfabeto passaria no `(?i)` e não seria achada pelo valor normalizado).
-- 3. "Outro" continua por último na lista.
-- 4. Marcar a plataforma depois da importação liga os detalhes já gravados: o portal passa a
--    atualizar só a outra ponta e o texto da ligação. A importação continua apagando e inserindo.
--
-- Sem tabela nova: o grant de `tipo_de_identificador` é o da 0030.

update tipo_de_identificador set ordem = 8 where codigo = 'outro';

insert into tipo_de_identificador (codigo, rotulo, formato, exemplo, ordem) values
  ('plataforma_da_varredura', 'Varredura · Plataforma da coleta', '(?ai)databricks', 'databricks', 7);

grant update (outro_id, ligacao) on detalhe_da_varredura to painel_app;
