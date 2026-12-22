-- P185: a dependência confirmada a partir de uma ligação da varredura guarda de onde veio. Ao
-- confirmar, `varredura_fonte` recebe a fonte da sugestão e `varredura_em` e
-- `varredura_evidencia` (números, porta, datas; nada pessoal) ficam: a ficha mostra "veio da
-- varredura". A `fonte` continua a da ficha (`ficha:d1`): a ligação se edita e se apaga como
-- as outras. Sem preencher as antigas: o UPDATE passaria pelo gatilho de auditoria e poria uma
-- alteração falsa no histórico de cada ficha, e a evidência delas já foi limpa.
-- Fonte nova entra por migration, no check abaixo.

alter table dependencia add column varredura_fonte text
  check (varredura_fonte in ('entra', 'azure', 'databricks', 'illumio'));
alter table dependencia add constraint fonte_da_varredura_tem_data
  check (varredura_fonte is null or varredura_em is not null);

comment on column dependencia.varredura_fonte is
  'Da varredura, já confirmada: a fonte da sugestão de onde a ligação veio (P185).';
