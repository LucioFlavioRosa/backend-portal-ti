-- Versão da Aegea de migrations/0050_recertificacao_pelo_owner.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- O texto da recertificação nomeia o Owner, que aprova o selo desde a P106 (rodada de
-- correções, 13/12/2026). Só dados, e só o fim do texto que a 0025 gravou: "(responsável
-- técnico)" vira "(Owner)". Os meses não mudam. Rodar de novo não muda nada.

update profundidade
   set descricao = replace(descricao, '(responsável técnico)', '(Owner)')
 where position('(responsável técnico)' in descricao) > 0;
