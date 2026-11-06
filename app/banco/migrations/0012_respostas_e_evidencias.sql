-- As respostas da ficha e as evidências. Nascem vazias.

create table resposta (
  ativo_id uuid not null references ativo(id),
  pergunta_id text not null,
  valor jsonb not null,
  nao_sei boolean not null default false,
  origem text not null check (origem in ('declarada', 'derivada', 'carga')),
  derivada_de text check (derivada_de in ('registro', 'onde_roda')),
  respondida_por uuid references usuario(id),
  respondida_em timestamptz not null default now(),
  versao int not null default 1,
  primary key (ativo_id, pergunta_id),
  constraint derivada_tem_fonte check ((origem = 'derivada') = (derivada_de is not null))
);
comment on column resposta.pergunta_id is 'Id de `pergunta`. Sem FK: a pergunta muda por migration e a resposta antiga fica.';

create table evidencia (
  id uuid primary key default gen_random_uuid(),
  ativo_id uuid not null references ativo(id),
  pergunta_id text not null,
  nome text not null,
  caminho_blob text not null unique,
  tamanho bigint not null check (tamanho > 0),
  tipo_mime text not null,
  enviada_por uuid references usuario(id),
  enviada_em timestamptz not null default now()
);
create index evidencia_ativo on evidencia (ativo_id, pergunta_id);

-- Apagar resposta é a pessoa limpar o campo, ou um derivado que deixou de valer.
-- Evidência não se apaga: é prova.
grant select, insert, update, delete on resposta to painel_app;
grant select, insert on evidencia to painel_app;

-- O Postgres exige CREATE do novo dono na transferência; revogado no fim do arquivo.
grant create on schema public to painel_auditoria;

-- A função genérica da 0011 não diz qual pergunta mudou, e registraria data e autor a cada gravação.
create or replace function registrar_alteracao_de_resposta()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  anterior jsonb := to_jsonb(old);
  novo     jsonb := to_jsonb(new);
  linha    jsonb := to_jsonb(coalesce(new, old));
  nome     text;
  autor    uuid;
begin
  begin
    autor := nullif(current_setting('painel.usuario_id', true), '')::uuid;
  exception when others then
    autor := null;
  end;

  foreach nome in array array['valor', 'nao_sei', 'origem'] loop
    if (anterior ->> nome) is distinct from (novo ->> nome) then
      insert into ativo_auditoria
        (ativo_id, tabela, campo, valor_anterior, valor_novo, usuario_id, origem)
      values (
        (linha ->> 'ativo_id')::uuid,
        tg_table_name,
        (linha ->> 'pergunta_id') || ':' || nome,
        anterior ->> nome,
        novo ->> nome,
        autor,
        session_user
      );
    end if;
  end loop;

  return coalesce(new, old);
end;
$$;

alter function registrar_alteracao_de_resposta() owner to painel_auditoria;

create trigger auditar_resposta
  after insert or update or delete on resposta
  for each row execute function registrar_alteracao_de_resposta();

revoke create on schema public from painel_auditoria;
