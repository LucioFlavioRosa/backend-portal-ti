# Aplica as migrations como conta comum, como no Postgres gerenciado do Azure.
# Superusuário ignora as checagens de posse e esconderia a falha.
param([string]$Versao = '17')
$raiz = Split-Path -Parent $PSScriptRoot
$nome = "pg-comum-$Versao"
docker rm -f $nome 2>$null | Out-Null
docker run -d --name $nome -e POSTGRES_PASSWORD=postgres -v "$raiz\app\banco\migrations:/migrations:ro" "postgres:$Versao-alpine" | Out-Null
try {
  do {
    Start-Sleep -Seconds 1
    docker exec $nome pg_isready -h 127.0.0.1 -U postgres 2>$null | Out-Null
  } until ($LASTEXITCODE -eq 0)
  docker exec $nome psql -q -U postgres -c "create role aplicador login createrole createdb password 'aplicador'" -c "create database alvo owner aplicador"
  docker exec -e PGPASSWORD=aplicador $nome sh -c 'for f in /migrations/*.sql; do psql -h 127.0.0.1 -U aplicador -d alvo -q -v ON_ERROR_STOP=1 -f "$f" || exit 1; done'
  if ($LASTEXITCODE -ne 0) { throw 'As migrations falharam como conta comum.' }
  docker exec -e PGPASSWORD=aplicador $nome psql -h 127.0.0.1 -U aplicador -d alvo -tAc "select string_agg(distinct proowner::regrole::text, ',' order by proowner::regrole::text) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = 'public' and p.prosecdef"
  docker exec -e PGPASSWORD=aplicador $nome psql -h 127.0.0.1 -U aplicador -d alvo -tAc "select count(*) from pg_roles r where r.rolname like 'painel%' and has_schema_privilege(r.rolname, 'public', 'CREATE')"
} finally {
  docker rm -f $nome | Out-Null
}
