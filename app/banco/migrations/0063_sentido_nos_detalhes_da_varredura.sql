-- Detalhes da varredura (D1): o sentido de cada objeto do Databricks na coleta, pela linhagem e
-- pela ação de uso. `leitura`, `escrita` ou os dois; nulo quando não se sabe (o CSV do conciliador,
-- que continua aceito, não traz sentido). Não confundir com o sentido da dependência
-- (`sentido_externo`, envia/recebe).

alter table detalhe_da_varredura
  add column sentido text check (sentido in ('leitura', 'escrita', 'leitura_e_escrita'));

create index detalhe_da_varredura_sentido on detalhe_da_varredura (ativo_id, fonte, sentido);
