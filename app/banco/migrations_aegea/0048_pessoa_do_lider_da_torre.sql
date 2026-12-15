-- Versão da Aegea de migrations/0048_pessoa_do_lider_da_torre.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- O líder da torre passa a ser uma pessoa do cadastro (rodada de correções, 13/12/2026,
-- CA-284, P98, P111; estrutura autorizada pelo dono do produto).
--
-- `pessoa_id`: a pessoa que é o líder; o nome mostrado é o dela, e renomear a pessoa
-- renomeia o líder. Nulo só no líder antigo que a 0051 não conseguiu ligar (nome ambíguo),
-- que sai no `relatorio_de_lideres`.
-- `ativo`: trocar o líder cria a linha do novo e desliga a do anterior, sem apagá-la: o
-- histórico dos ativos ainda aponta para ela e precisa dizer o nome de antes.
--
-- O nome só é único entre os líderes em vigor da torre que não têm pessoa. A mesma pessoa
-- pode estar em duas linhas em vigor da torre (nomes que só diferem no acento, ligados pela
-- 0051): a torre fica com dois líderes até alguém escolher um, sem o sistema escolher. Os direitos de `painel_app` na tabela (0044) já cobrem as colunas novas.

alter table lider_da_torre
  add column pessoa_id uuid references pessoa(id),
  add column ativo boolean not null default true;

drop index lider_da_torre_nome_unico;
create unique index lider_da_torre_nome_unico_sem_pessoa
  on lider_da_torre (torre_id, lower(nome)) where ativo and pessoa_id is null;
create index lider_da_torre_pessoa on lider_da_torre (pessoa_id);

comment on column lider_da_torre.pessoa_id is 'A pessoa que é o líder; o nome mostrado é o dela.';
comment on column lider_da_torre.ativo is 'Falso no líder substituído: fica para o histórico dos ativos.';
