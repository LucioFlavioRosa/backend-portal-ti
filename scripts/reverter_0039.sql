-- Reversão manual da 0039 (perfis superusuário, comum e owner), para voltar à imagem
-- anterior. Rode como administrador do Postgres, numa transação, só se o deploy for
-- desfeito. Não apaga nada: as cópias da 0039 continuam onde estão.
--
--   * os papéis antigos voltam a valer;
--   * só volta ao papel antigo quem ainda está com a concessão Comum que a 0039 fez (o
--     carimbo em `comum_concedido_em`). Quem teve o acesso mudado depois (promovido,
--     rebaixado, outras torres) fica como está: a decisão posterior vale;
--   * as torres não se mexem: a 0039 não as tocou, e mudar o escopo é nova concessão, que
--     muda o carimbo e tira a conta da reversão;
--   * as perguntas restritas voltam a quem as lia antes.
-- Rodar de novo não muda nada.

begin;

-- Os papéis que a 0039 inativou: os de toda atribuição copiada, mais os do catálogo antigo.
update papel set ativo = true
 where (codigo in (select papel_codigo from papel_atribuicao_anterior)
        or codigo in ('leitura', 'responsavel', 'gestor_torre', 'levantamento',
                      'arquitetura', 'catalogo', 'plataforma'))
   and codigo not in ('superusuario', 'comum')
   and not ativo;

update usuario u
   set papel_id           = p.id,
       acesso_irrestrito  = c.acesso_irrestrito,
       papel_concedido_em = clock_timestamp()
  from papel_atribuicao_anterior c
  join papel p on p.codigo = c.papel_codigo
 where u.id = c.usuario_id
   and u.papel_id = (select id from papel where codigo = 'comum')
   and u.papel_concedido_em = c.comum_concedido_em;

update pergunta q
   set restrita_a = r.restrita_a
  from pergunta_restricao_anterior r
 where q.id = r.pergunta_id
   and q.restrita_a is distinct from r.restrita_a;

commit;
