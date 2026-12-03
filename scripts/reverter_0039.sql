-- Reversão manual da 0039 (perfis superusuário, comum e owner), para voltar à imagem
-- anterior. Rode como administrador do Postgres, numa transação, só se o deploy for
-- desfeito. Não apaga nada: as cópias da 0039 continuam onde estão.
--
--   * os papéis antigos voltam a valer;
--   * quem está como Comum e tinha papel antigo volta ao papel antigo, com as torres;
--   * quem virou superusuário depois do deploy continua superusuário (o código antigo
--     lê as bandeiras, e o superusuário tem todas);
--   * as perguntas restritas voltam a quem as lia antes.
-- Rodar de novo não muda nada.

begin;

update papel set ativo = true
 where codigo in (select distinct papel_codigo from papel_atribuicao_anterior)
    or codigo in ('leitura', 'responsavel', 'gestor_torre', 'levantamento',
                  'arquitetura', 'catalogo', 'plataforma');

update usuario u
   set papel_id           = p.id,
       acesso_irrestrito  = c.acesso_irrestrito,
       papel_concedido_em = clock_timestamp()
  from papel_atribuicao_anterior c
  join papel p on p.codigo = c.papel_codigo
 where u.id = c.usuario_id
   and u.papel_id = (select id from papel where codigo = 'comum');

insert into usuario_escopo (usuario_id, dimensao, valor)
select c.usuario_id, 'torre', t
  from papel_atribuicao_anterior c, unnest(c.torres) t
 where not exists (
   select 1 from usuario_escopo e
    where e.usuario_id = c.usuario_id and e.dimensao = 'torre' and e.valor = t
 );

update pergunta q
   set restrita_a = r.restrita_a
  from pergunta_restricao_anterior r
 where q.id = r.pergunta_id
   and q.restrita_a is distinct from r.restrita_a;

commit;
