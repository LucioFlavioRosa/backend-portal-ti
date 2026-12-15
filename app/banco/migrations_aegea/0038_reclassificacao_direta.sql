-- Versão da Aegea de migrations/0038_reclassificacao_direta.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- A reclassificação passa a valer na hora, sem pedido nem aprovação da Arquitetura.
--
-- Os pedidos que ainda esperavam decisão são arquivados sem aplicar: o ativo fica como está,
-- o pedido fica guardado com a data e o motivo, e o histórico do ativo ganha um evento. Nada
-- se apaga. As travas passam a aceitar o arquivado, que não tem quem decidiu.
-- Rodar de novo não arquiva nada a mais nem repete o evento.

alter table pedido_de_reclassificacao
  drop constraint if exists pedido_de_reclassificacao_situacao_check,
  drop constraint if exists decisao_completa;

alter table pedido_de_reclassificacao
  add constraint pedido_de_reclassificacao_situacao_check
    check (situacao in ('pendente', 'aprovado', 'recusado', 'arquivado')),
  add constraint decisao_completa check (
    (situacao = 'pendente') = (decidido_em is null)
    and (situacao in ('pendente', 'arquivado')) = (decidido_por is null)
  );

with arquivados as (
  update pedido_de_reclassificacao
     set situacao = 'arquivado',
         decidido_em = now(),
         motivo_da_decisao =
           'Arquivado sem aplicar: a reclassificação passou a valer na hora, sem aprovação.'
   where situacao = 'pendente'
  returning id, ativo_id, justificativa
)
insert into ativo_evento (ativo_id, tipo, texto, dados)
select ativo_id,
       'reclassificacao_arquivada',
       'Pedido de reclassificação arquivado sem aplicar: a reclassificação passou a valer '
         || 'na hora, sem aprovação.',
       jsonb_build_object('pedido', id, 'justificativa', justificativa)
  from arquivados;
