-- Ajustes pós-teste no localhost (18/11/2026), C2: a proposta automática nunca é "Manter" para
-- versão sem o suporte padrão. As propostas da Peers já gravadas para versão só em suporte
-- estendido passam a "Evitar". Decisão da Arquitetura (outra fonte) não muda. Nada é apagado.
update tecnologia
   set radar = 'evitar'
 where radar_fonte = 'Proposta Peers'
   and radar = 'manter'
   and fim_suporte_padrao <= current_date
   and fim_suporte_estendido > current_date;
-- Proibido decidido barra só o ativo registrado depois da decisão (§11.3): a legenda diz isso.
update radar
   set descricao = 'Sair com prioridade; ativo registrado depois da decisão não pode usá-la sem exceção'
 where codigo = 'proibido';