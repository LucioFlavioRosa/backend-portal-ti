-- Versão da Aegea de migrations/0049_sem_o_nome_da_consultoria.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- O nome da consultoria sai dos valores do produto (rodada de correções, 13/12/2026, CA-287).
--
-- Só dados, e renomear é mapear: a fonte da proposta de radar "Proposta Peers" vira
-- "Proposta", e nos dois termos do glossário troca-se só o trecho que cita a consultoria;
-- o resto do texto fica como está. A fonte que a Arquitetura escreveu ao decidir não muda,
-- nem dado de pessoa. Rodar de novo não muda nada.

update tecnologia set radar_fonte = 'Proposta' where radar_fonte = 'Proposta Peers';

update termo_do_glossario
   set definicao = replace(definicao, 'A Peers confirma e conclui.',
                           'Quem edita o ativo confirma e conclui.')
 where codigo = 'fila-de-classificacao';

-- O código também é texto que a API devolve; nada aponta para ele.
update termo_do_glossario
   set codigo = 'proposta',
       rotulo = replace(rotulo, 'Proposta Peers', 'Proposta'),
       termo = replace(termo, 'Proposta Peers', 'Proposta'),
       definicao = replace(definicao, 'sugerido pela Peers', 'sugerido pelo portal')
 where codigo = 'proposta-peers';
