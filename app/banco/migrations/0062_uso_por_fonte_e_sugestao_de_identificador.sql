-- Varreduras brutas, etapa 1B: o uso medido por fonte e a sugestão de identificador técnico.
--
-- `uso_do_ativo` (0032) guarda uma medição só. A regra combinada do uso em 90 dias ("sim" se
-- qualquer fonte mostra atividade; "não" só quando todas as que cobrem o ativo não mostram
-- nada; sem fonte, "sem informação") precisa do que cada fonte disse: uma linha por (ativo,
-- fonte), a coleta mais nova substitui a anterior, a anterior fica na auditoria pelo gatilho.
--
-- A linha da varredura que casa só por nome parecido não grava dado no ativo: o mais parecido
-- recebe uma sugestão de identificador técnico, que o Owner ou o superusuário confirma (vira
-- `ativo_identificador`) ou descarta (`sugestao_descartada`, alvo `identificador`). Sem gatilho
-- de auditoria aqui, pela mesma razão da 0030: o valor iria ao histórico, que quem só lê vê.
--
-- `importacao_id` aponta para `importacao_da_varredura` (0034); não depende da 0061.

create table uso_por_fonte (
  ativo_id uuid not null references ativo(id),
  fonte text not null check (fonte in ('entra', 'azure', 'databricks', 'illumio')),
  com_atividade_90d boolean not null,
  -- Contagem da própria fonte (acessos, execuções, logins, fluxos); nula quando ela não conta.
  acessos bigint check (acessos >= 0),
  coletado_em date not null,
  importacao_id uuid references importacao_da_varredura(id),
  atualizado_em timestamptz not null default now(),
  primary key (ativo_id, fonte)
);

-- A coleta se substitui; não se apaga.
grant select, insert, update on uso_por_fonte to painel_app;

create trigger auditar_uso_por_fonte
  after insert or update or delete on uso_por_fonte
  for each row execute function registrar_alteracao();

create table sugestao_de_identificador (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  tipo text not null references tipo_de_identificador(codigo) check (tipo <> 'outro'),
  valor text not null check (length(trim(valor)) > 0),
  valor_normalizado text not null,   -- trim + minúsculas, como em `ativo_identificador`
  -- O nome de sistema que pareceu com o do ativo (aplicativo, catálogo, rótulo). Nunca pessoa.
  nome_na_varredura text not null check (length(trim(nome_na_varredura)) > 0),
  fonte text not null check (fonte in ('entra', 'azure', 'databricks', 'illumio')),
  coletado_em date not null,
  semelhanca real not null check (semelhanca > 0 and semelhanca <= 1),
  importacao_id uuid references importacao_da_varredura(id),
  criado_em timestamptz not null default now(),
  unique (ativo_id, tipo, valor_normalizado)
);

-- Sai ao confirmar ou descartar: o que fica é o identificador ou o descarte.
grant select, insert, update, delete on sugestao_de_identificador to painel_app;

-- A medição que a combinação das fontes gravou é marcada: só ela é regravada pela combinação,
-- mesmo por coleta mais velha de outra fonte. A declarada e a do CSV do conciliador, não.
alter table uso_do_ativo add column combinada boolean not null default false;
alter table uso_do_ativo add constraint combinada_so_da_varredura
  check (not combinada or origem = 'varredura');
