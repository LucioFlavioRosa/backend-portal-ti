-- O nome da consultoria sai dos valores do produto (rodada de correções, 13/12/2026, CA-287).
--
-- Só dados, e renomear é mapear: a fonte da proposta de radar "Proposta Peers" vira
-- "Proposta", e os dois termos do glossário que citavam a consultoria passam a não citar.
-- A fonte que a Arquitetura escreveu ao decidir não muda, nem dado de pessoa. Rodar de
-- novo não muda nada.

update tecnologia set radar_fonte = 'Proposta' where radar_fonte = 'Proposta Peers';

update termo_do_glossario
   set definicao = 'Ativos com alguma resposta “Não sei” na classificação, à espera de quem edita o ativo confirmar e concluir.'
 where codigo = 'fila-de-classificacao' and definicao ~* 'peers';

-- O código também é texto que a API devolve; nada aponta para ele.
update termo_do_glossario
   set codigo = 'proposta',
       rotulo = 'Proposta',
       termo = 'Proposta',
       definicao = 'Valor sugerido pelo portal a partir dos dados disponíveis. Fica marcado até alguém confirmar.'
 where codigo = 'proposta-peers';
