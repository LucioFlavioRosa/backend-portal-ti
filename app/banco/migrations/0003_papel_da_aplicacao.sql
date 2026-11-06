-- A conta da aplicação é restrita para limitar o estrago de uma injeção de SQL.
-- `painel_app` não tem login: quem entra nele é a identidade do back.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'painel_app') then
    create role painel_app nologin;
  end if;
end $$;

do $$
begin
  execute format('grant connect on database %I to painel_app', current_database());
end $$;

grant usage on schema public to painel_app;

grant select on papel, usuario, usuario_escopo, acesso_log, usuario_auditoria to painel_app;

-- O login cria o usuário e atualiza a identidade. Autorização só por `conceder_acesso`.
grant insert on usuario to painel_app;
grant update (nome, email, ultimo_acesso_em, ativo) on usuario to painel_app;

grant insert on acesso_log to painel_app;
grant usage, select on sequence acesso_log_id_seq to painel_app;
