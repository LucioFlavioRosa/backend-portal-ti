-- Versão da Aegea de migrations/0054_rotulos_de_onde_roda_e_sem_resposta.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- Os rótulos de onde roda passam a ser os do protótipo HTML, e o código `confirmar` passa a
-- "Sem resposta" (rodada FN, decisões D18 e D19 do dono do produto, 14/12/2026).
--
-- Só dados: os códigos ficam, e nenhuma linha de `ativo` ou `ativo_hospedagem` muda. O código
-- `confirmar` continua sendo "ninguém respondeu ainda", não o "Não sei" de uma pessoa, que
-- fica em `ativo.campos_nao_sei` (0053). Idempotente.

update hospedagem set rotulo = 'Assinatura Azure da Aegea' where codigo = 'azure';
update hospedagem set rotulo = 'Data center próprio' where codigo = 'onprem';
update hospedagem set rotulo = 'Sem resposta' where codigo = 'confirmar';
update situacao_ativo set rotulo = 'Sem resposta' where codigo = 'confirmar';
