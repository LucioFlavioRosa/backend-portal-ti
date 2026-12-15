-- Versão da Aegea de migrations/0044_dados_novos_do_registro.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- Os dados que o modal de registro pergunta e o ativo ainda não guardava (Rodada AL,
-- 12/12/2026, Q3, Q8, Q10, Q13 e o desenho aprovado da paridade HTML × portal).
--
-- Os 248 ativos existentes ficam com os campos novos vazios: nenhuma resposta é inventada.
-- A exigência vale para o registro novo; nos antigos, o vazio aparece como "Faltando".

-- 1. Líderes da torre: uma torre pode ter mais de um (Projetos e Transformação tem três).
-- O texto de `torre.lider` é copiado para cá e a coluna fica até a P98.
create table lider_da_torre (
  id uuid primary key default gen_random_uuid(),
  torre_id text not null references torre(id),
  nome text not null,
  ordem int not null default 0,
  versao int not null default 1,
  criado_por uuid references usuario(id),
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
create unique index lider_da_torre_nome_unico on lider_da_torre (torre_id, lower(nome));
-- Igual ao `n2`: só se apaga o líder que nenhum ativo usa; a chave estrangeira barra o resto.

insert into lider_da_torre (torre_id, nome, ordem)
  select id, btrim(lider), 1 from torre where nullif(btrim(lider), '') is not null
on conflict do nothing;

-- 2. O ativo.
alter table ativo
  add column familia text,
  add column natureza_declarada text references natureza(codigo),
  add column lider_da_torre_id uuid references lider_da_torre(id),
  add column owner_id uuid references pessoa(id),
  add column bp_n2_id text references n2(id),
  add column bp_nao_se_aplica boolean not null default false,
  add column responsavel_negocio_nao_se_aplica boolean not null default false,
  add column acesso_canal text check (acesso_canal in ('servicenow', 'outros')),
  add column acesso_outro_canal text,
  add column tecnologias_texto text;
create index ativo_lider_da_torre on ativo (lider_da_torre_id);
create index ativo_bp_n2 on ativo (bp_n2_id);

comment on column ativo.familia is 'Família do produto (protótipo HTML): agrupa, como o nome.';
comment on column ativo.natureza_declarada is 'O tipo que quem registrou disse; a natureza calculada continua mandando.';
comment on column ativo.owner_id is 'Owner do ativo; o owner do N2 é só a sugestão inicial (P46 b).';
comment on column ativo.bp_n2_id is 'BP de negócio: um N2 do grupo dos Business Partners.';
comment on column ativo.tecnologias_texto is 'Tecnologias de base em texto livre, sem ligação com o Catálogo (P88).';

-- 3. A ligação de dados: o que passa por ela, separado da observação (RU-P7).
alter table dependencia add column dados text;
