-- Versão da Aegea de migrations/0047_perfil_owner.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- Perfil Owner, concedido pelo superusuário (P106, decidida em 13/12/2026).
--
-- O owner deixa de ser automático (0039): quem edita um ativo é o superusuário ou o
-- usuário com este perfil que está no campo Owner do ativo (`ativo.owner_id`, ligado à
-- conta pela `pessoa.usuario_id`). Os responsáveis técnico e de negócio passam a ser só
-- informação. O perfil registra ativos e edita a ficha dos seus; o resto fica desligado.
-- Só cria o perfil: ninguém muda de perfil aqui, e nenhum ativo muda de Owner. Quem
-- concede é o superusuário, por `conceder_acesso`, como os outros perfis. Sem tabela nova.
-- Rodar de novo não muda nada.

insert into papel (codigo, nome, le_inventario, registra_ativo, edita_ficha_propria,
                   edita_ficha_da_torre, edita_qualquer_ficha, define_responsaveis,
                   classifica_fila, decide_reclassificacao, aprova_selo_de_qualquer_ficha,
                   cadastra_tecnologia, define_radar, aceita_excecao, resolve_divergencia,
                   administra_acessos, administra_dicionarios, certifica_ficha,
                   mantem_identificadores, importa_varredura)
values
  ('owner', 'Owner',
   true, true, true, false, false, false, false, false, false, false,
   false, false, false, false, false, false, false, false)
on conflict (codigo) do nothing;
