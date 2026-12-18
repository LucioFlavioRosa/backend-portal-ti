-- Juntar nomes na tela "Ligações sem cadastro" (CA-424 a CA-426): o superusuário diz que dois
-- nomes digitados nas ligações são o mesmo sistema fora do inventário. Só agrupa na tela: o
-- texto das fichas não muda.
--
-- `nome` e `principal` são nomes normalizados pela aplicação
-- (`dominio/nome_do_ativo.nome_normalizado`). Um nome tem no máximo um vínculo vigente.
-- Desfazer não apaga: marca quem e quando, e a decisão fica no histórico.

create table if not exists mesmo_sistema (
  id uuid primary key default gen_random_uuid(),
  nome text not null check (length(nome) between 1 and 1000),
  principal text not null check (length(principal) between 1 and 1000),
  decidido_por uuid not null references usuario(id),
  decidido_em timestamptz not null default now(),
  desfeito_por uuid references usuario(id),
  desfeito_em timestamptz,
  constraint nome_diferente_do_principal check (nome <> principal),
  constraint desfeito_por_inteiro check ((desfeito_por is null) = (desfeito_em is null))
);
create unique index if not exists mesmo_sistema_um_vinculo_vigente
  on mesmo_sistema (nome) where desfeito_em is null;

-- Histórico: não se apaga. `update` só para registrar quem desfez.
grant select, insert on mesmo_sistema to painel_app;
grant update (desfeito_por, desfeito_em) on mesmo_sistema to painel_app;
