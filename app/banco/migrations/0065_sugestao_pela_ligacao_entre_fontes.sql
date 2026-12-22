-- Casamento prévio entre as fontes: a sugestão de identificador pela ligação entre as fontes.
--
-- 1. A área do resultado da importação bruta guarda também os elos da coleta (o recurso da
--    Azure e o seu grupo e tag, a identidade gerenciada do recurso, o aplicativo e os schemas do
--    Databricks), sem ativo: só nomes de sistema e GUIDs de aplicativo, nunca pessoa. Só o grupo
--    do grafo fica sem ativo, e some com o resto da área ao aplicar, ao falhar ou em 24 h.
-- 2. A sugestão de identificador diz o motivo: nome parecido (com a semelhança, como antes) ou
--    ligação entre fontes (sem semelhança, com o caminho em palavras para a pergunta da ficha).
--    O caminho só tem nomes de sistema.

alter table resultado_da_importacao alter column ativo_id drop not null;
alter table resultado_da_importacao add constraint resultado_sem_ativo_so_no_grafo
  check (ativo_id is not null or grupo = 'grafo_da_coleta');

alter table sugestao_de_identificador
  add column motivo text not null default 'nome_parecido'
    check (motivo in ('nome_parecido', 'ligacao_entre_fontes')),
  add column ligacao text check (length(trim(ligacao)) > 0),
  alter column semelhanca drop not null;

alter table sugestao_de_identificador add constraint sugestao_de_identificador_motivo_coerente
  check (
    (motivo = 'nome_parecido' and semelhanca is not null and ligacao is null)
    or (motivo = 'ligacao_entre_fontes' and semelhanca is null and ligacao is not null)
  );
