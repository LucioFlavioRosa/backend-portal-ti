-- Envio único (P178): os recursos da Azure e os aplicativos do Entra ID que só casam por sugestão
-- ficam na guarda da simulação como índice, para a ligação, o uso e o login que os citam pelo nome
-- ficarem guardados também.
--
-- 1. Papel novo `indice`: o nome do recurso (ou o resumo do nome do aplicativo) na chave e os
--    identificadores pendentes dele em `chaves_da_ponta`. Nunca é dado do ativo: nenhum aplicador
--    o lê, e confirmar não o faz entrar.
-- 2. Vive só na simulação (`guardado_ate` nulo): ao aplicar, as linhas que dependem dele já levam
--    os identificadores do recurso ou do aplicativo, e ele sai. Some também quando a simulação
--    vence ou falha, como o resto da guarda sem prazo.
--
-- Depende da 0066.

alter table dado_da_sugestao drop constraint dado_da_sugestao_papel_check;
alter table dado_da_sugestao add constraint dado_da_sugestao_papel_check
  check (papel in ('pendente', 'base', 'indice'));

alter table dado_da_sugestao drop constraint dado_da_sugestao_papel;
alter table dado_da_sugestao add constraint dado_da_sugestao_papel check (
  (papel = 'pendente' and (cardinality(chaves_da_ponta) > 0 or cardinality(chaves_da_outra) > 0))
  or (papel = 'base' and ativo_id is not null and cardinality(chaves_da_ponta) = 0
      and cardinality(chaves_da_outra) = 0 and guardado_ate is not null)
  or (papel = 'indice' and ativo_id is null and outro_ativo_id is null
      and cardinality(chaves_da_ponta) > 0 and cardinality(chaves_da_outra) = 0
      and guardado_ate is null)
);
