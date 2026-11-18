-- Ajustes pós-teste no localhost (18/11/2026), B1: a t1 volta para a ficha e é obrigatória na
-- Intermediária da automação operacional (oráculo F do refinamento de campos). A 0023 a tinha
-- restringido; a t2 continua restrita. Nenhuma resposta muda.
update pergunta set destino = 'ficha', restrita_a = null where id = 't1';