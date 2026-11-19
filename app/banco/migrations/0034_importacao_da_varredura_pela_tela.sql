-- Importação da varredura pela tela (U1). Quem tem `importa_varredura` sobe o CSV de sugestões
-- (V4) ou de detalhes (D1), vê a simulação e aplica. As regras são as dos comandos: a tela só
-- recebe o arquivo e guarda o histórico. O arquivo não fica guardado; na aplicação ele volta
-- da tela e precisa ter o mesmo SHA-256 do que foi simulado.

alter table papel add column importa_varredura boolean not null default false;
update papel set importa_varredura = true where codigo = 'plataforma';

create table importacao_da_varredura (
  id uuid primary key default gen_random_uuid(),
  tipo text not null check (tipo in ('sugestoes', 'detalhes')),
  nome_do_arquivo text not null check (length(nome_do_arquivo) between 1 and 255),
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  tamanho integer not null check (tamanho > 0),
  linhas integer not null check (linhas >= 0),
  situacao text not null default 'simulada' check (situacao in ('simulada', 'aplicada')),
  resumo_da_simulacao jsonb not null,
  relatorio_da_simulacao bytea not null,
  resumo_da_aplicacao jsonb,
  relatorio_da_aplicacao bytea,
  simulada_por uuid not null references usuario(id),
  simulada_em timestamptz not null default now(),
  aplicada_por uuid references usuario(id),
  aplicada_em timestamptz,
  constraint aplicada_por_inteiro check (
    (situacao = 'aplicada') = (
      aplicada_por is not null and aplicada_em is not null
      and resumo_da_aplicacao is not null and relatorio_da_aplicacao is not null
    )
  )
);
create index importacao_da_varredura_recentes on importacao_da_varredura (simulada_em desc);

-- Histórico: não se apaga. `update` só para registrar a aplicação.
grant select, insert, update on importacao_da_varredura to painel_app;
