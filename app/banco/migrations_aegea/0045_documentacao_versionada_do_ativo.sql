-- Versão da Aegea de migrations/0045_documentacao_versionada_do_ativo.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- A documentação do ativo (i10) com versões: cada envio é um link ou um arquivo novo,
-- numerado 1, 2, 3... por ativo. O número mais alto é a versão atual (decisão do dono do
-- produto de 13/12/2026, PENDENCIAS P103). A 0046 transforma o link e os arquivos antigos.

create table documentacao_versao (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  numero int not null check (numero >= 1),
  tipo text not null check (tipo in ('link', 'arquivo')),
  url text check (url ~* '^https?://[^\s]+$' and char_length(url) <= 2048),
  -- O arquivo é uma evidência da i10: o byte fica no Blob e o download é o da evidência.
  evidencia_id uuid unique references evidencia(id),
  enviada_por uuid references usuario(id),
  enviada_em timestamptz not null default now(),
  -- Fecha a corrida de dois envios ao mesmo tempo; o índice também serve à leitura da ficha.
  constraint documentacao_versao_numero_unico unique (ativo_id, numero),
  constraint documentacao_versao_coerente check (
    (tipo = 'link' and url is not null and evidencia_id is null)
    or (tipo = 'arquivo' and evidencia_id is not null and url is null)
  )
);
comment on table documentacao_versao is
  'Versões da documentação do ativo (i10). A de número mais alto é a atual.';

-- Uma versão é registro, como a evidência: não se altera nem se apaga.
