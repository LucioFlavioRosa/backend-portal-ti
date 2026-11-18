-- Ajustes pós-teste no localhost (18/11/2026), C3: o que acontece com a tecnologia fora de um
-- ativo, como a exclusão do catálogo, fica registrado aqui. Excluir é `ativa = false`: a linha
-- fica. A trilha não se altera nem se apaga.
create table tecnologia_evento (
  id uuid primary key default gen_random_uuid(),
  tecnologia_id uuid not null references tecnologia(id),
  texto text not null check (length(trim(texto)) > 0),
  usuario_id uuid references usuario(id),
  em timestamptz not null default now()
);
create index tecnologia_evento_tecnologia on tecnologia_evento (tecnologia_id, em);

grant select, insert on tecnologia_evento to painel_app;