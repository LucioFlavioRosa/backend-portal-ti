-- Revisão de textos (backlog de 11/11/2026, item 3): descrições dos dicionários em formato
-- de rótulo, sem frase explicativa. Só muda texto exibido; códigos e ordens continuam os mesmos.

update criticidade set descricao = 'Contorno possível por até 1 dia útil' where codigo = 'Média';

update profundidade set tempo_estimado = 'só Camada 1' where codigo = 'basica';
update profundidade
   set descricao = 'Recertificação: ' || meses_do_selo || ' meses (responsável técnico)';

update hospedagem set subtitulo = null where codigo in ('saas', 'confirmar');
