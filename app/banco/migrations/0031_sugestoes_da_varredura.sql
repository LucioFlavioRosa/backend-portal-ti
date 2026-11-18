-- Varreduras na plataforma, V2: o que a varredura encontra entra como sugestão a confirmar, com
-- a fonte e a data. Não conta como resposta, não gera derivado nem ligação e não entra nos
-- indicadores até uma pessoa confirmar. Só uma pessoa transforma a sugestão em `declarada`.
-- Fonte nova entra por migration, nos checks abaixo.

-- resposta: a origem nova, com a fonte e a data obrigatórias
alter table resposta drop constraint resposta_origem_check;
alter table resposta add constraint resposta_origem_valida
  check (origem in ('declarada', 'derivada', 'carga', 'varredura'));
alter table resposta add column varredura_fonte text
  check (varredura_fonte in ('entra', 'azure', 'databricks', 'illumio'));
alter table resposta add column varredura_em date;
alter table resposta add column varredura_evidencia text;   -- curta: "17 schemas, 25 jobs ativos"
alter table resposta add constraint varredura_tem_fonte
  check ((origem = 'varredura') = (varredura_fonte is not null and varredura_em is not null));

-- tecnologia ligada
alter table ativo_tecnologia drop constraint ativo_tecnologia_origem_check;
alter table ativo_tecnologia add constraint ativo_tecnologia_origem_valida
  check (origem in ('pessoa', 'proposta', 'exemplo', 'carga', 'varredura'));
alter table ativo_tecnologia add column varredura_fonte text
  check (varredura_fonte in ('entra', 'azure', 'databricks', 'illumio'));
alter table ativo_tecnologia add column varredura_em date;
alter table ativo_tecnologia add constraint tecnologia_da_varredura_tem_fonte
  check ((origem = 'varredura') = (varredura_fonte is not null and varredura_em is not null));

-- onde roda: a hospedagem sugerida fica em `ativo_hospedagem`, não confirmada, com a fonte aqui
alter table ativo add column hospedagem_varredura_fonte text
  check (hospedagem_varredura_fonte in ('entra', 'azure', 'databricks', 'illumio'));
alter table ativo add column hospedagem_varredura_em date;

-- dependência
alter table dependencia add column a_confirmar boolean not null default false;
alter table dependencia add column varredura_em date;
alter table dependencia add column varredura_evidencia text;
alter table dependencia add constraint a_confirmar_so_da_varredura
  check (not a_confirmar or fonte like 'varredura:%');

-- o que foi descartado não volta na rodada seguinte
create table sugestao_descartada (
  ativo_id uuid not null references ativo(id),
  alvo text not null,                 -- 'resposta:s2', 'hospedagem', 'tecnologia', 'dependencia'
  valor_normalizado text not null,
  fonte text not null,
  descartada_por uuid references usuario(id),
  descartada_em timestamptz not null default now(),
  primary key (ativo_id, alvo, valor_normalizado)
);
grant select, insert on sugestao_descartada to painel_app;

-- A sugestão que diverge do que uma pessoa disse não grava na ficha; fica aqui, para a leitura
-- abrir a divergência `varredura` (PENDENCIAS P54). Uma por alvo: a coleta mais nova vence.
create table sugestao_em_conflito (
  ativo_id uuid not null references ativo(id),
  alvo text not null,                 -- 'resposta:s2' ou 'hospedagem': tecnologia e dependência a mais
                                      -- não contradizem a ficha, só acrescentam
  valor text not null,
  fonte text not null check (fonte in ('entra', 'azure', 'databricks', 'illumio')),
  coletado_em date not null,
  evidencia text,
  registrado_em timestamptz not null default now(),
  primary key (ativo_id, alvo)
);
grant select, insert, update on sugestao_em_conflito to painel_app;
