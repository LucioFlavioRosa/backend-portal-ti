-- A torre dos BPs: qualquer torre cadastrada recebe a marca (CA-353 a CA-361).
-- Nenhuma regra do banco barra ativo nem líder na torre marcada: o índice
-- `torre_um_grupo_de_bps` só garante uma torre marcada por vez, e fica como está. A 0018 dizia
-- "sem líder", mas isso só valia na aplicação, que deixa de recusar. Só os comentários mudam.

comment on column torre.business_partners is
  'A torre dos BPs: marcada, só uma; os itens dela (n2) são lidos como BPs, e ela recebe ativos e líder.';

comment on column ativo.n2_id is
  'O N2 da torre; na torre marcada como dos BPs, o BP do ativo (o mesmo valor, lido como BP).';

comment on column ativo.bp_n2_id is
  'BP de negócio: um item da torre marcada como dos BPs, em ativo de outra torre. Item de torre que deixou de ser a dos BPs fica gravado e é lido como sem resposta.';
