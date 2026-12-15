-- Versão da Aegea de migrations/0042_ativo_so_com_o_que_o_registro_pergunta.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- O ativo tem só o que o modal de registro pergunta (decisão do dono do produto, 11/12/2026).
-- Substitui as decisões sobre profundidade, camadas 2 a 5 e "Crítico na Intermediária" do
-- refinamento de campos (README de 16/11/2026, PR 2 e PR 5) e da 0026.
--
-- Fica na ficha o que o modal grava: d1 (Integrações), o2, o3, i8, i10 e s4
-- (`app/dominio/perguntas.py`, PERGUNTAS_DO_REGISTRO). O resto sai pelo caminho da 0020 e da
-- 0023: destino 'retirada' não se pergunta, não se mostra e não conta; as respostas ficam no
-- banco e no histórico. A restrita guarda `restrita_a` (a 0023 permite), e o que já foi
-- respondido continua visível só a quem a via.
-- Só dados: nenhuma tabela, coluna ou resposta muda. Idempotente.

update pergunta set destino = 'retirada'
 where destino <> 'retirada'
   and id in (
     -- o modal não toca
     'd5', 'a2', 't1', 'b2', 'o1', 'o4', 'o5', 'c1', 'm2', 'e1', 'p1', 'p2', 'o8',
     'a6', 'a7', 'a4', 's7', 's9',
     -- derivadas de respostas do modal só em parte dos casos, e as dependências de
     -- infraestrutura e de impacto
     's1', 's2', 's3', 'i4', 'i5', 'i6', 'i11', 'd2', 'd3',
     -- restritas
     'd4', 't2', 'o9', 'o10', 'c3', 'e3', 'i9', 's6', 's8'
   );
