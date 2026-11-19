-- Varreduras na plataforma, V3: o uso medido do ativo. Informação de apoio, com data e origem:
-- não entra em completude nem em pendência. A medição mais recente vale; a anterior fica no
-- histórico (`ativo_auditoria`, pelo gatilho), com antes e depois.

create table uso_do_ativo (
  ativo_id uuid primary key references ativo(id),
  pessoas_que_usam int check (pessoas_que_usam >= 0),
  acessos_30d int check (acessos_30d >= 0),
  sem_uso_90d boolean not null,
  medido_em date not null,
  origem text not null check (origem in ('declarada', 'varredura')),
  fonte text check (fonte in ('entra', 'azure', 'databricks', 'illumio')),
  versao int not null default 1,
  atualizado_por uuid references usuario(id),
  atualizado_em timestamptz not null default now(),
  constraint fonte_so_da_varredura check ((origem = 'varredura') = (fonte is not null)),
  -- Com acesso no mês, não está sem uso há 90 dias (a regra também está no domínio).
  constraint uso_coerente check (not (sem_uso_90d and coalesce(acessos_30d, 0) > 0))
);

-- A medição se substitui; não se apaga.
grant select, insert, update on uso_do_ativo to painel_app;

create trigger auditar_uso_do_ativo
  after insert or update or delete on uso_do_ativo
  for each row execute function registrar_alteracao();
