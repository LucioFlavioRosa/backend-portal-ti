-- Refinamento de campos, PR 5 (§6.1): "Como pedir acesso ou suporte", o link do item no
-- catálogo de serviços. Opcional, fora da completude. Só acrescenta: nada é apagado.
alter table ativo add column if not exists acesso_suporte_url text;

alter table ativo drop constraint if exists acesso_suporte_url_e_link;
alter table ativo add constraint acesso_suporte_url_e_link
  check (
    acesso_suporte_url is null
    or (acesso_suporte_url ~* '^https?://[^\s]+$' and char_length(acesso_suporte_url) <= 2048)
  );

comment on column ativo.acesso_suporte_url is
  'Link do item no catálogo de serviços para pedir acesso ou suporte (http ou https).';
