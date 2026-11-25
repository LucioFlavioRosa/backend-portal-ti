-- Módulo e extensão respondem tudo; o que ficar em branco vale o do sistema principal
-- (decisão do dono do produto, 24/11/2026). As dispensas abaixo escondiam o contrato e a
-- continuidade do módulo, e a continuidade da extensão. Sai só a configuração do catálogo:
-- nenhuma resposta é tocada. A herança quando vazia está em `app/dominio/perguntas.py`.

delete from pergunta_dispensa
 where por = 'natureza'
   and codigo = 'modulo'
   and pergunta_id in ('o3', 'o4', 'o5', 'o6', 'o8', 'o9', 'o10', 'i4', 'i5', 'i11', 'i12');

delete from pergunta_dispensa
 where por = 'natureza'
   and codigo = 'extensao'
   and pergunta_id in ('i4', 'i5', 'i11', 'i12');
