-- A plataforma da varredura: a marca na ficha que diz qual ativo é o Databricks, a outra ponta
-- dos detalhes que a coleta do Databricks grava em cada ativo. Com um único ativo marcado, cada
-- ativo com detalhes ganha a ligação de dados com ele, a confirmar; sem marca ou com duas, nenhuma.
--
-- 1. O tipo novo não é chave de casamento: nenhum leitor da varredura o traz, e o casamento só
--    compara os identificadores que a linha da coleta traz.
-- 2. O formato aceita só "databricks", sem diferença de maiúsculas (o domínio aplica
--    `re.fullmatch` sobre o valor sem espaços nas pontas).
-- 3. "Outro" continua por último na lista.
--
-- Só dado no dicionário: sem tabela nova, o grant de `tipo_de_identificador` é o da 0030.

update tipo_de_identificador set ordem = 8 where codigo = 'outro';

insert into tipo_de_identificador (codigo, rotulo, formato, exemplo, ordem) values
  ('plataforma_da_varredura', 'Varredura · Plataforma da coleta', '(?i)databricks', 'databricks', 7);
