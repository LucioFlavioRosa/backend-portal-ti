-- Desempenho do envio da linhagem: a poda da guarda acha os elos ao redor dos identificadores
-- confirmados pelo índice, em vez de ler o grafo inteiro da área a cada parte.
--
-- 1. `nos`: as chaves dos nós que o elo do grafo da coleta toca (`tipo:valor`, na forma que o
--    grafo compara) e o nome do aplicativo que ele dá; calculadas pelo portal ao gravar. Só o elo
--    (`grafo_da_coleta`) tem; a outra linha da área fica nula.
-- 2. O elo gravado antes desta migration (importação em andamento no deploy) fica sem `nos`: o
--    portal o acha pelo segundo índice e, nessa importação, lê o grafo inteiro como antes.
--
-- Depende da 0061 e da 0065.

alter table resultado_da_importacao add column nos text[];

create index resultado_da_importacao_por_no on resultado_da_importacao using gin (nos)
  where grupo = 'grafo_da_coleta';
create index resultado_da_importacao_elo_sem_nos on resultado_da_importacao (importacao_id)
  where grupo = 'grafo_da_coleta' and nos is null;
