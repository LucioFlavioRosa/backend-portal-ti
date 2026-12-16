-- Planilha de ativos (.xlsx): o mesmo histórico da importação pela tela (0034) guarda a
-- simulação e a aplicação da planilha, com o tipo `planilha`. A tabela, os direitos e o
-- SHA-256 do arquivo não mudam; só o tipo aceito.

alter table importacao_da_varredura drop constraint importacao_da_varredura_tipo_check;
alter table importacao_da_varredura
  add constraint importacao_da_varredura_tipo_check
  check (tipo in ('sugestoes', 'detalhes', 'planilha'));
