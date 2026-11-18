-- Ajustes pós-teste no localhost (18/11/2026), D5: o glossário fala a língua de quem usa. Os
-- códigos dos questionários (Q2, Q4, Q6, Q7) e as etiquetas entre colchetes viram explicação
-- em linguagem comum. Os códigos das linhas não mudam; nenhum termo é apagado.
update termo_do_glossario
   set rotulo = 'De onde veio a informação',
       termo = 'De onde veio a informação',
       definicao = 'Cada informação da ficha mostra de onde veio: a planilha das torres, as '
                || 'entrevistas do levantamento ou o próprio portal.'
 where codigo = 'etiquetas-inventario-q2';

update termo_do_glossario
   set rotulo = 'Entrevistas do levantamento',
       termo = 'Entrevistas do levantamento',
       definicao = 'As entrevistas feitas antes do portal, sobre o sistema, a infraestrutura, a '
                || 'segurança e os dados. O que foi respondido nelas aparece na ficha como dado '
                || 'da carga inicial.'
 where codigo = 'q2-q4-q6-q7';